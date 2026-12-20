"""Dristik's own research data warehouse.

Every successful provider response (today: DataForSEO) is also written here, permanently, so
Dristik builds a keyword, ranking, SERP, ad and link database of its own while the provider keeps
features working. Over time this lets features read owned data and history instead of paying for
the same lookup again.

Tenant isolation and licensing
------------------------------
Every row carries a ``scope`` and a ``data_classification``:

* ``PROVIDER_LICENSED`` (DataForSEO responses): ``scope`` is the organization that paid for the
  call. Only that organization reads it. This holds for BYOK *and* built-in-key calls by default.
* ``RESEARCH_SHARE_BUILTIN_DATA=true`` (off by default; turn on only once the provider's terms
  allow re-serving data across customers) stores built-in-key responses under ``scope='platform'``,
  readable by every organization, and lets ``shared_cache`` answer identical requests for free.
  BYOK data is never shared.
* ``DRISTIK_OBSERVED`` (Dristik's own crawler/verifier): ``scope='dristik'``, public-web facts
  Dristik collected itself, readable by every organization.

``org_access`` records which entities (keywords, domains) each organization fetched, so browsing
the keyword database only lists what that organization has itself researched; nothing reveals what
another customer looked up.

Storage
-------
``WAREHOUSE_DATABASE_URL`` (``postgresql://…``) puts the warehouse in Postgres. Otherwise it is a
SQLite file (``WAREHOUSE_DB`` or ``<DATA_DIR>/dristik_warehouse.db``). All SQL here is written to
run unchanged on both.

Every value keeps its provenance: ``source`` names the provider and ``first_observed`` /
``last_observed`` say when Dristik saw it. Values are third-party estimates or observations, never
filled in when absent.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
from app.db.compat import connect as db_connect
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

logger = logging.getLogger(__name__)

SOURCE = "dataforseo"
_schema_ready: Dict[str, bool] = {}
_schema_lock = threading.Lock()

KEYWORD_PATHS = (
    "/v3/dataforseo_labs/google/keyword_overview/live",
    "/v3/dataforseo_labs/google/keyword_ideas/live",
    "/v3/dataforseo_labs/google/keyword_suggestions/live",
    "/v3/dataforseo_labs/google/related_keywords/live",
)
RANKED_PATH = "/v3/dataforseo_labs/google/ranked_keywords/live"
SERP_PATH = "/v3/serp/google/organic/live/advanced"
BACKLINKS_PATH = "/v3/backlinks/backlinks/live"
REFDOMAINS_PATH = "/v3/backlinks/referring_domains/live"
SUMMARY_PATH = "/v3/backlinks/summary/live"
# Responses that describe the public web and do not depend on who asked: safe to answer another
# organization's identical request from. Live SERPs and AI answers are excluded (always fetched fresh).
SHAREABLE_PREFIXES = ("/v3/dataforseo_labs/", "/v3/backlinks/")

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS kw_metrics (
        scope TEXT NOT NULL, keyword TEXT NOT NULL, location_code INTEGER NOT NULL, language_code TEXT NOT NULL,
        search_volume INTEGER, cpc REAL, competition REAL, competition_level TEXT, keyword_difficulty INTEGER,
        intent TEXT, serp_features TEXT, source TEXT NOT NULL, data_classification TEXT NOT NULL,
        first_observed TEXT NOT NULL, last_observed TEXT NOT NULL, observations INTEGER NOT NULL DEFAULT 1,
        PRIMARY KEY (scope, keyword, location_code, language_code))""",
    "CREATE INDEX IF NOT EXISTS idx_kw_metrics_market ON kw_metrics(scope, location_code, language_code, keyword)",
    """CREATE TABLE IF NOT EXISTS kw_monthly (
        scope TEXT NOT NULL, keyword TEXT NOT NULL, location_code INTEGER NOT NULL, language_code TEXT NOT NULL,
        year INTEGER NOT NULL, month INTEGER NOT NULL, search_volume INTEGER, last_observed TEXT NOT NULL,
        PRIMARY KEY (scope, keyword, location_code, language_code, year, month))""",
    """CREATE TABLE IF NOT EXISTS kw_discovered (
        scope TEXT NOT NULL, keyword TEXT NOT NULL, location_code INTEGER NOT NULL, language_code TEXT NOT NULL, via TEXT NOT NULL,
        parent_keyword TEXT, first_observed TEXT NOT NULL, last_observed TEXT NOT NULL,
        PRIMARY KEY (scope, keyword, location_code, language_code, via))""",
    """CREATE TABLE IF NOT EXISTS domain_rankings (
        scope TEXT NOT NULL, domain TEXT NOT NULL, keyword TEXT NOT NULL, location_code INTEGER NOT NULL, language_code TEXT NOT NULL,
        observed_date TEXT NOT NULL, position INTEGER NOT NULL, url TEXT, etv REAL, source TEXT NOT NULL,
        data_classification TEXT NOT NULL,
        PRIMARY KEY (scope, domain, keyword, location_code, language_code, observed_date))""",
    "CREATE INDEX IF NOT EXISTS idx_domain_rankings_kw ON domain_rankings(scope, domain, observed_date)",
    """CREATE TABLE IF NOT EXISTS serp_snapshots (
        snapshot_id TEXT PRIMARY KEY, scope TEXT NOT NULL, keyword TEXT NOT NULL, location_code INTEGER NOT NULL,
        language_code TEXT NOT NULL, device TEXT NOT NULL, observed_at TEXT NOT NULL, results_count INTEGER,
        features TEXT NOT NULL, organic TEXT NOT NULL, source TEXT NOT NULL, data_classification TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_serp_snapshots_kw ON serp_snapshots(scope, keyword, location_code, observed_at)",
    """CREATE TABLE IF NOT EXISTS ad_observations (
        scope TEXT NOT NULL, keyword TEXT NOT NULL, location_code INTEGER NOT NULL, language_code TEXT NOT NULL, observed_date TEXT NOT NULL,
        advertiser_domain TEXT NOT NULL, position INTEGER, title TEXT, description TEXT, url TEXT, source TEXT NOT NULL,
        data_classification TEXT NOT NULL,
        PRIMARY KEY (scope, keyword, location_code, language_code, observed_date, advertiser_domain))""",
    "CREATE INDEX IF NOT EXISTS idx_ads_domain ON ad_observations(scope, advertiser_domain, observed_date)",
    """CREATE TABLE IF NOT EXISTS link_edges (
        scope TEXT NOT NULL, source_url TEXT NOT NULL, target_url TEXT NOT NULL, source_domain TEXT NOT NULL, target_domain TEXT NOT NULL,
        anchor TEXT, dofollow INTEGER, item_type TEXT, source_domain_rank INTEGER, spam_score INTEGER,
        provider_first_seen TEXT, provider_last_seen TEXT, is_lost INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL,
        data_classification TEXT NOT NULL, link_state TEXT, http_status INTEGER, rel TEXT, last_verified TEXT,
        first_observed TEXT NOT NULL, last_observed TEXT NOT NULL,
        PRIMARY KEY (scope, source_url, target_url))""",
    "CREATE INDEX IF NOT EXISTS idx_link_edges_target ON link_edges(scope, target_domain, last_observed)",
    "CREATE INDEX IF NOT EXISTS idx_link_edges_source ON link_edges(scope, source_domain)",
    """CREATE TABLE IF NOT EXISTS refdomain_edges (
        scope TEXT NOT NULL, target_domain TEXT NOT NULL, referring_domain TEXT NOT NULL, domain_rank INTEGER, backlinks INTEGER,
        spam_score INTEGER, provider_first_seen TEXT, lost_date TEXT, source TEXT NOT NULL,
        data_classification TEXT NOT NULL, first_observed TEXT NOT NULL, last_observed TEXT NOT NULL,
        PRIMARY KEY (scope, target_domain, referring_domain))""",
    "CREATE INDEX IF NOT EXISTS idx_refdomain_ref ON refdomain_edges(scope, referring_domain)",
    """CREATE TABLE IF NOT EXISTS domain_link_history (
        scope TEXT NOT NULL, domain TEXT NOT NULL, observed_date TEXT NOT NULL, backlinks INTEGER, referring_domains INTEGER,
        domain_rank INTEGER, spam_score INTEGER, source TEXT NOT NULL, data_classification TEXT NOT NULL,
        PRIMARY KEY (scope, domain, observed_date))""",
    """CREATE TABLE IF NOT EXISTS shared_cache (
        cache_key TEXT PRIMARY KEY, path TEXT NOT NULL, result_json TEXT NOT NULL, fetched_at TEXT NOT NULL,
        expires_at TEXT NOT NULL)""",
    # Append-only link state history: one row each time a link's state, anchor or rel changes.
    """CREATE TABLE IF NOT EXISTS link_observations (
        observation_id TEXT PRIMARY KEY, scope TEXT NOT NULL, source_url TEXT NOT NULL, target_url TEXT NOT NULL,
        target_domain TEXT NOT NULL, observed_at TEXT NOT NULL, link_state TEXT NOT NULL, http_status INTEGER,
        anchor TEXT, dofollow INTEGER, rel TEXT, source TEXT NOT NULL, data_classification TEXT NOT NULL,
        content_hash TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_link_obs_edge ON link_observations(scope, source_url, target_url, observed_at)",
    "CREATE INDEX IF NOT EXISTS idx_link_obs_target ON link_observations(scope, target_domain, observed_at)",
    """CREATE TABLE IF NOT EXISTS org_access (
        org_id TEXT NOT NULL, dataset TEXT NOT NULL, entity_key TEXT NOT NULL, location_code INTEGER NOT NULL DEFAULT 0,
        first_observed TEXT NOT NULL, last_observed TEXT NOT NULL,
        PRIMARY KEY (org_id, dataset, entity_key, location_code))""",
]

TABLES = ("kw_metrics", "kw_monthly", "kw_discovered", "domain_rankings", "serp_snapshots", "ad_observations",
          "link_edges", "refdomain_edges", "domain_link_history", "link_observations", "shared_cache")


# ----------------------------------------------------------------------------------------- storage
def _url() -> str:
    explicit = (os.getenv("WAREHOUSE_DATABASE_URL") or "").strip()
    if explicit:
        return explicit
    try:
        from app.core.config import settings

        configured = str(getattr(settings, "WAREHOUSE_DATABASE_URL", "") or "").strip()
        if configured:
            return configured
    except Exception:  # settings unavailable in some scripts
        pass
    path = os.getenv("WAREHOUSE_DB")
    if not path:
        from app.core.config import data_path

        path = data_path("dristik_warehouse.db")
    return f"sqlite:///{path}"


def is_postgres(url: Optional[str] = None) -> bool:
    return (url or _url()).lower().startswith(("postgresql", "postgres:"))


class Conn:
    """Thin DB-API wrapper: ``?`` placeholders and dict rows on SQLite and Postgres alike."""

    def __init__(self, url: str):
        self.pg = is_postgres(url)
        if self.pg:
            import psycopg
            from psycopg.rows import dict_row

            dsn = re.sub(r"^postgresql\+\w+://", "postgresql://", url)
            self._c = psycopg.connect(dsn, row_factory=dict_row)
        else:
            path = url.split("sqlite:///", 1)[1] if url.startswith("sqlite:///") else url
            if path != ":memory:":
                os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
            self._c = db_connect(path, timeout=30)
            self._c.row_factory = sqlite3.Row
            self._c.execute("PRAGMA journal_mode=WAL")
            self._c.execute("PRAGMA busy_timeout=10000")

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.pg else sql

    def execute(self, sql: str, params: Sequence[Any] = ()):
        return self._c.execute(self._sql(sql), tuple(params))

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        rows = [tuple(r) for r in rows]
        if not rows:
            return
        if self.pg:
            with self._c.cursor() as cur:
                cur.executemany(self._sql(sql), rows)
        else:
            self._c.executemany(sql, rows)

    def all(self, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.execute(sql, params).fetchall()]

    def one(self, sql: str, params: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
        row = self.execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    def commit(self) -> None:
        self._c.commit()

    def close(self) -> None:
        self._c.close()

    def __enter__(self) -> "Conn":
        return self

    def __exit__(self, exc_type, *_):
        try:
            if exc_type is None:
                self.commit()
        finally:
            self.close()


def connect() -> Conn:
    url = _url()
    conn = Conn(url)
    if not _schema_ready.get(url):
        with _schema_lock:
            if not _schema_ready.get(url):
                for stmt in SCHEMA:
                    conn.execute(stmt)
                conn.commit()
                _schema_ready[url] = True
    return conn


def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() not in ("0", "false", "no", "off", "")


def enabled() -> bool:
    return _flag("RESEARCH_WAREHOUSE_ENABLED", "true")


def share_builtin_enabled() -> bool:
    """Re-serve built-in-key provider data across organizations. Off unless explicitly enabled."""
    return enabled() and _flag("RESEARCH_SHARE_BUILTIN_DATA", "false")


PROVIDER_LICENSED = "PROVIDER_LICENSED"
DRISTIK_OBSERVED = "DRISTIK_OBSERVED"
PLATFORM_SCOPE = "platform"
DRISTIK_SCOPE = "dristik"


def write_scope(org_id: str, credential_mode: str) -> str:
    """Where a provider response is stored: the paying organization, or ``platform`` when sharing is on."""
    return PLATFORM_SCOPE if (credential_mode == "env" and share_builtin_enabled()) else org_id


def readable_scopes(org_id: str) -> List[str]:
    scopes = [org_id, DRISTIK_SCOPE]
    if share_builtin_enabled():
        scopes.append(PLATFORM_SCOPE)
    return scopes


def _in(scopes: Sequence[str]) -> str:
    return ",".join("?" * len(scopes))


# ----------------------------------------------------------------------------------------- helpers
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _int(v: Any) -> Optional[int]:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def host(value: Any) -> str:
    text = str(value or "").strip().lower()
    if "://" in text:
        text = text.split("://", 1)[1]
    return text.split("/", 1)[0].split(":", 1)[0].removeprefix("www.")


_host = host


def _kw(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()[:200]


def _market(payload: Sequence[Dict[str, Any]], block: Optional[Dict[str, Any]] = None) -> Optional[tuple]:
    body = payload[0] if payload and isinstance(payload[0], dict) else {}
    loc = _int(body.get("location_code")) or _int((block or {}).get("location_code"))
    lang = str(body.get("language_code") or (block or {}).get("language_code") or "").lower()
    if not loc or not lang:
        return None
    return loc, lang


def _blocks(result: Any) -> List[Dict[str, Any]]:
    return [b for b in (result or []) if isinstance(b, dict)]


def _items(result: Any) -> List[Dict[str, Any]]:
    blocks = _blocks(result)
    return [i for i in (blocks[0].get("items") or []) if isinstance(i, dict)] if blocks else []


def content_hash(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


# ----------------------------------------------------------------------------------------- shared cache
def cache_key(path: str, payload: Sequence[Dict[str, Any]]) -> str:
    return hashlib.sha256((path + json.dumps(list(payload), sort_keys=True)).encode()).hexdigest()


def shareable(path: str) -> bool:
    return path.startswith(SHAREABLE_PREFIXES)


def shared_get(path: str, payload: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not (share_builtin_enabled() and shareable(path)):
        return None
    try:
        with connect() as conn:
            row = conn.one("SELECT result_json, fetched_at FROM shared_cache WHERE cache_key = ? AND expires_at > ?",
                           (cache_key(path, payload), _now().isoformat()))
    except Exception as exc:
        logger.warning("Warehouse shared-cache read failed: %s", type(exc).__name__)
        return None
    if not row:
        return None
    return {"result": json.loads(row["result_json"]), "fetched_at": row["fetched_at"]}


def shared_put(path: str, payload: Sequence[Dict[str, Any]], result: Any, fetched_at: str, ttl: timedelta) -> None:
    """Only called for built-in-key responses, and only stored when sharing is enabled."""
    if not (share_builtin_enabled() and shareable(path)):
        return
    try:
        with connect() as conn:
            conn.execute(
                "INSERT INTO shared_cache (cache_key, path, result_json, fetched_at, expires_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (cache_key) DO UPDATE SET result_json = excluded.result_json, "
                "fetched_at = excluded.fetched_at, expires_at = excluded.expires_at",
                (cache_key(path, payload), path, json.dumps(result), fetched_at, (_now() + ttl).isoformat()))
    except Exception as exc:
        logger.warning("Warehouse shared-cache write failed: %s", type(exc).__name__)


# ----------------------------------------------------------------------------------------- capture
class _Ctx:
    """One capture: who paid, where rows go, how they are classified."""

    def __init__(self, conn: Conn, org_id: str, scope: str, classification: str, at: str):
        self.conn, self.org_id, self.scope, self.cls, self.at = conn, org_id, scope, classification, at
        self.access: Dict[tuple, tuple] = {}

    def saw(self, dataset: str, key: str, location_code: int = 0) -> None:
        if self.org_id and key:
            self.access[(dataset, key, location_code)] = (self.org_id, dataset, key, location_code, self.at, self.at)

    def flush_access(self) -> None:
        self.conn.executemany(
            "INSERT INTO org_access (org_id, dataset, entity_key, location_code, first_observed, last_observed) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (org_id, dataset, entity_key, location_code) "
            "DO UPDATE SET last_observed = excluded.last_observed", self.access.values())


def capture(path: str, payload: Sequence[Dict[str, Any]], result: Any, *, org_id: str,
            credential_mode: str = "byok", observed_at: Optional[str] = None) -> Dict[str, int]:
    """Mine one successful provider response into the warehouse for the paying organization. Never raises."""
    if not enabled() or not org_id:
        return {}
    at = observed_at or _now().isoformat()
    try:
        with connect() as conn:
            ctx = _Ctx(conn, org_id, write_scope(org_id, credential_mode), PROVIDER_LICENSED, at)
            out: Dict[str, int] = {}
            if path in KEYWORD_PATHS:
                out = {"keywords": _capture_keywords(ctx, payload, result)}
            elif path == RANKED_PATH:
                out = _capture_ranked(ctx, payload, result)
            elif path == SERP_PATH:
                out = _capture_serp(ctx, payload, result)
            elif path == BACKLINKS_PATH:
                out = {"links": _capture_links(ctx, payload, result)}
            elif path == REFDOMAINS_PATH:
                out = {"referring_domains": _capture_refdomains(ctx, payload, result)}
            elif path == SUMMARY_PATH:
                out = {"link_history": _capture_summary(ctx, payload, result)}
            ctx.flush_access()
            return out
    except Exception as exc:  # capture must never break the feature that paid for the data
        logger.warning("Warehouse capture for %s failed: %s", path, type(exc).__name__)
    return {}


_KW_UPSERT = (
    "INSERT INTO kw_metrics (scope, keyword, location_code, language_code, search_volume, cpc, competition, "
    "competition_level, keyword_difficulty, intent, serp_features, source, data_classification, first_observed, "
    "last_observed, observations) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1) "
    "ON CONFLICT (scope, keyword, location_code, language_code) DO UPDATE SET "
    "search_volume = COALESCE(excluded.search_volume, kw_metrics.search_volume), "
    "cpc = COALESCE(excluded.cpc, kw_metrics.cpc), "
    "competition = COALESCE(excluded.competition, kw_metrics.competition), "
    "competition_level = COALESCE(excluded.competition_level, kw_metrics.competition_level), "
    "keyword_difficulty = COALESCE(excluded.keyword_difficulty, kw_metrics.keyword_difficulty), "
    "intent = COALESCE(excluded.intent, kw_metrics.intent), "
    "serp_features = COALESCE(excluded.serp_features, kw_metrics.serp_features), "
    "last_observed = excluded.last_observed, observations = kw_metrics.observations + 1"
)
_KW_MONTHLY_UPSERT = (
    "INSERT INTO kw_monthly (scope, keyword, location_code, language_code, year, month, search_volume, last_observed) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (scope, keyword, location_code, language_code, year, month) "
    "DO UPDATE SET search_volume = excluded.search_volume, last_observed = excluded.last_observed"
)
_RANK_UPSERT = (
    "INSERT INTO domain_rankings (scope, domain, keyword, location_code, language_code, observed_date, position, url, etv, "
    "source, data_classification) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT "
    "(scope, domain, keyword, location_code, language_code, observed_date) DO UPDATE SET position = excluded.position, "
    "url = excluded.url, etv = COALESCE(excluded.etv, domain_rankings.etv)"
)


def _keyword_rows(ctx: _Ctx, data: Dict[str, Any], market: tuple):
    kw = _kw(data.get("keyword"))
    if not kw:
        return None, []
    info = data.get("keyword_info") or {}
    props = data.get("keyword_properties") or {}
    intent = (data.get("search_intent_info") or {}).get("main_intent")
    features = (data.get("serp_info") or {}).get("serp_item_types")
    loc, lang = market
    metric = (ctx.scope, kw, loc, lang, _int(info.get("search_volume")), _num(info.get("cpc")), _num(info.get("competition")),
              info.get("competition_level"), _int(props.get("keyword_difficulty")), intent,
              json.dumps([str(f) for f in features]) if isinstance(features, list) else None, SOURCE, ctx.cls, ctx.at, ctx.at)
    monthly = [(ctx.scope, kw, loc, lang, _int(m.get("year")), _int(m.get("month")), _int(m.get("search_volume")), ctx.at)
               for m in (info.get("monthly_searches") or [])
               if isinstance(m, dict) and _int(m.get("year")) and _int(m.get("month"))]
    ctx.saw("keyword", kw, loc)
    return metric, monthly


def _capture_keywords(ctx: _Ctx, payload, result) -> int:
    metrics, monthly = [], []
    for block in _blocks(result):
        market = _market(payload, block)
        if not market:
            continue
        candidates = [block["seed_keyword_data"]] if isinstance(block.get("seed_keyword_data"), dict) else []
        for item in block.get("items") or []:
            if isinstance(item, dict):
                candidates.append(item.get("keyword_data") if isinstance(item.get("keyword_data"), dict) else item)
        for data in candidates:
            m, mm = _keyword_rows(ctx, data, market)
            if m:
                metrics.append(m)
                monthly += mm
    ctx.conn.executemany(_KW_UPSERT, metrics)
    ctx.conn.executemany(_KW_MONTHLY_UPSERT, monthly)
    return len(metrics)


def _capture_ranked(ctx: _Ctx, payload, result) -> Dict[str, int]:
    body = payload[0] if payload and isinstance(payload[0], dict) else {}
    domain = host(body.get("target"))
    day = ctx.at[:10]
    metrics, monthly, ranks = [], [], {}
    for block in _blocks(result):
        market = _market(payload, block)
        if not market:
            continue
        for item in block.get("items") or []:
            if not isinstance(item, dict):
                continue
            m, mm = _keyword_rows(ctx, item.get("keyword_data") or {}, market)
            if not m:
                continue
            metrics.append(m)
            monthly += mm
            serp = (item.get("ranked_serp_element") or {}).get("serp_item") or {}
            pos = _int(serp.get("rank_group"))
            if domain and pos:
                key = (ctx.scope, domain, m[1], market[0], market[1], day)
                if key not in ranks or pos < ranks[key][6]:
                    ranks[key] = (*key, pos, serp.get("url"), _num(serp.get("etv")), SOURCE, ctx.cls)
    if domain:
        ctx.saw("domain", domain)
    ctx.conn.executemany(_KW_UPSERT, metrics)
    ctx.conn.executemany(_KW_MONTHLY_UPSERT, monthly)
    ctx.conn.executemany(_RANK_UPSERT, ranks.values())
    return {"keywords": len(metrics), "rankings": len(ranks)}


def _capture_serp(ctx: _Ctx, payload, result) -> Dict[str, int]:
    body = payload[0] if payload and isinstance(payload[0], dict) else {}
    blocks = _blocks(result)
    block = blocks[0] if blocks else {}
    market = _market(payload, block)
    keyword = _kw(body.get("keyword") or block.get("keyword"))
    if not (market and keyword):
        return {}
    loc, lang = market
    day = ctx.at[:10]
    ctx.saw("keyword", keyword, loc)
    organic, features, discovered, ads, ranks = [], [], [], {}, {}
    for item in block.get("items") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        if kind == "organic":
            pos = _int(item.get("rank_group"))
            dom = host(item.get("domain") or item.get("url"))
            if pos and dom:
                organic.append({"rank": pos, "domain": dom, "url": item.get("url")})
                key = (ctx.scope, dom, keyword, loc, lang, day)
                if key not in ranks or pos < ranks[key][6]:
                    ranks[key] = (*key, pos, item.get("url"), None, SOURCE, ctx.cls)
            continue
        if kind and kind not in features:
            features.append(kind)
        if kind == "paid":
            dom = host(item.get("domain") or item.get("url"))
            if dom and dom not in ads:
                ads[dom] = (ctx.scope, keyword, loc, lang, day, dom, _int(item.get("rank_group")),
                            (item.get("title") or "")[:300], (item.get("description") or "")[:600], item.get("url"),
                            SOURCE, ctx.cls)
        elif kind in ("related_searches", "people_also_ask"):
            via = "serp_related_searches" if kind == "related_searches" else "serp_people_also_ask"
            for sub in item.get("items") or []:
                text = _kw(sub if isinstance(sub, str) else (sub or {}).get("title"))
                if text and text != keyword:
                    discovered.append((ctx.scope, text, loc, lang, via, keyword, ctx.at, ctx.at))
                    ctx.saw("keyword", text, loc)
    ctx.conn.execute(
        "INSERT INTO serp_snapshots (snapshot_id, scope, keyword, location_code, language_code, device, observed_at, "
        "results_count, features, organic, source, data_classification) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (f"serp_{uuid.uuid4().hex[:16]}", ctx.scope, keyword, loc, lang, str(body.get("device") or "desktop"), ctx.at,
         _int(block.get("se_results_count")), json.dumps(features), json.dumps(organic[:100]), SOURCE, ctx.cls))
    ctx.conn.executemany(_RANK_UPSERT, ranks.values())
    ctx.conn.executemany(
        "INSERT INTO kw_discovered (scope, keyword, location_code, language_code, via, parent_keyword, first_observed, "
        "last_observed) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (scope, keyword, location_code, language_code, via) "
        "DO UPDATE SET last_observed = excluded.last_observed", discovered)
    ctx.conn.executemany(
        "INSERT INTO ad_observations (scope, keyword, location_code, language_code, observed_date, advertiser_domain, "
        "position, title, description, url, source, data_classification) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (scope, keyword, location_code, language_code, observed_date, advertiser_domain) DO UPDATE SET "
        "position = excluded.position, title = excluded.title, description = excluded.description, url = excluded.url",
        ads.values())
    return {"serp": 1, "rankings": len(ranks), "discovered": len(discovered), "ads": len(ads)}


def record_link_state(conn: Conn, *, scope: str, source_url: str, target_url: str, target_domain: str, state: str,
                      http_status: Optional[int], anchor: Optional[str], dofollow: Optional[bool], rel: Optional[str],
                      source: str, classification: str, at: str) -> bool:
    """Append a link observation only when something changed since the last one (dedup by content hash)."""
    digest = content_hash(state, http_status, anchor, dofollow, rel)
    last = conn.one("SELECT content_hash FROM link_observations WHERE scope = ? AND source_url = ? AND target_url = ? "
                    "ORDER BY observed_at DESC LIMIT 1", (scope, source_url, target_url))
    if last and last["content_hash"] == digest:
        return False
    conn.execute(
        "INSERT INTO link_observations (observation_id, scope, source_url, target_url, target_domain, observed_at, link_state, "
        "http_status, anchor, dofollow, rel, source, data_classification, content_hash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (f"lob_{uuid.uuid4().hex[:16]}", scope, source_url, target_url, target_domain, at, state, http_status, anchor,
         None if dofollow is None else int(bool(dofollow)), rel, source, classification, digest))
    return True


_LINK_UPSERT = (
    "INSERT INTO link_edges (scope, source_url, target_url, source_domain, target_domain, anchor, dofollow, item_type, "
    "source_domain_rank, spam_score, provider_first_seen, provider_last_seen, is_lost, source, data_classification, "
    "link_state, http_status, rel, last_verified, first_observed, last_observed) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT (scope, source_url, target_url) DO UPDATE SET "
    "anchor = COALESCE(excluded.anchor, link_edges.anchor), dofollow = COALESCE(excluded.dofollow, link_edges.dofollow), "
    "item_type = COALESCE(excluded.item_type, link_edges.item_type), "
    "source_domain_rank = COALESCE(excluded.source_domain_rank, link_edges.source_domain_rank), "
    "spam_score = COALESCE(excluded.spam_score, link_edges.spam_score), "
    "provider_last_seen = COALESCE(excluded.provider_last_seen, link_edges.provider_last_seen), "
    "is_lost = excluded.is_lost, link_state = excluded.link_state, "
    "http_status = COALESCE(excluded.http_status, link_edges.http_status), rel = COALESCE(excluded.rel, link_edges.rel), "
    "last_verified = COALESCE(excluded.last_verified, link_edges.last_verified), last_observed = excluded.last_observed"
)


def _capture_links(ctx: _Ctx, payload, result) -> int:
    rows = 0
    for i in _items(result):
        src, dst = i.get("url_from"), i.get("url_to")
        if not (src and dst):
            continue
        src, dst = str(src)[:2000], str(dst)[:2000]
        tdom = host(i.get("domain_to") or dst)
        state = "lost" if i.get("is_lost") else ("broken" if i.get("is_broken") else "live")
        anchor = (i.get("anchor") or "")[:500]
        ctx.conn.execute(_LINK_UPSERT, (
            ctx.scope, src, dst, host(i.get("domain_from") or src), tdom, anchor, 1 if i.get("dofollow") else 0,
            i.get("item_type"), _int(i.get("domain_from_rank")), _int(i.get("backlink_spam_score")), i.get("first_seen"),
            i.get("last_seen"), 1 if i.get("is_lost") else 0, SOURCE, ctx.cls, state, None, None, None, ctx.at, ctx.at))
        record_link_state(ctx.conn, scope=ctx.scope, source_url=src, target_url=dst, target_domain=tdom, state=state,
                          http_status=None, anchor=anchor, dofollow=bool(i.get("dofollow")), rel=None, source=SOURCE,
                          classification=ctx.cls, at=ctx.at)
        ctx.saw("domain", tdom)
        rows += 1
    return rows


def _capture_refdomains(ctx: _Ctx, payload, result) -> int:
    body = payload[0] if payload and isinstance(payload[0], dict) else {}
    target = host(body.get("target"))
    if not target:
        return 0
    ctx.saw("domain", target)
    rows = []
    for i in _items(result):
        ref = host(i.get("domain"))
        if ref:
            rows.append((ctx.scope, target, ref, _int(i.get("rank")), _int(i.get("backlinks")),
                         _int(i.get("backlinks_spam_score")), i.get("first_seen"), i.get("lost_date"), SOURCE, ctx.cls,
                         ctx.at, ctx.at))
    ctx.conn.executemany(
        "INSERT INTO refdomain_edges (scope, target_domain, referring_domain, domain_rank, backlinks, spam_score, "
        "provider_first_seen, lost_date, source, data_classification, first_observed, last_observed) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (scope, target_domain, referring_domain) DO UPDATE SET "
        "domain_rank = COALESCE(excluded.domain_rank, refdomain_edges.domain_rank), "
        "backlinks = COALESCE(excluded.backlinks, refdomain_edges.backlinks), "
        "spam_score = COALESCE(excluded.spam_score, refdomain_edges.spam_score), lost_date = excluded.lost_date, "
        "last_observed = excluded.last_observed", rows)
    return len(rows)


def _capture_summary(ctx: _Ctx, payload, result) -> int:
    body = payload[0] if payload and isinstance(payload[0], dict) else {}
    blocks = _blocks(result)
    if not blocks:
        return 0
    row = blocks[0]
    domain = host(body.get("target") or row.get("target"))
    if not domain:
        return 0
    ctx.saw("domain", domain)
    ctx.conn.execute(
        "INSERT INTO domain_link_history (scope, domain, observed_date, backlinks, referring_domains, domain_rank, spam_score, "
        "source, data_classification) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (scope, domain, observed_date) "
        "DO UPDATE SET backlinks = excluded.backlinks, referring_domains = excluded.referring_domains, "
        "domain_rank = excluded.domain_rank, spam_score = excluded.spam_score",
        (ctx.scope, domain, ctx.at[:10], _int(row.get("backlinks")), _int(row.get("referring_domains")),
         _int(row.get("rank")), _int(row.get("backlinks_spam_score")), SOURCE, ctx.cls))
    return 1


# ----------------------------------------------------------------------------------------- reads (org-scoped)
def _envelope(rows_found: bool, method: str) -> Dict[str, Any]:
    return {"status": "OBSERVED_HISTORY" if rows_found else "NOT_MEASURED",
            "evidence_class": "ESTIMATED_THIRD_PARTY" if rows_found else "NONE",
            "provider": "dristik_warehouse", "origin_provider": SOURCE, "method": method,
            "reason": None if rows_found else "Dristik has not observed this yet. Run the matching research feature to collect it."}


def _newest(rows: Iterable[Dict[str, Any]], key) -> List[Dict[str, Any]]:
    """Collapse rows that exist in several readable scopes: keep the most recently observed."""
    best: Dict[Any, Dict[str, Any]] = {}
    for r in rows:
        k = key(r)
        if k not in best or (r.get("last_observed") or "") > (best[k].get("last_observed") or ""):
            best[k] = r
    return list(best.values())


def keyword_lookup(org_id: str, keywords: Sequence[str], location_code: int, language_code: str) -> Dict[str, Any]:
    kws = [k for k in dict.fromkeys(_kw(k) for k in keywords) if k][:500]
    if not kws:
        return {**_envelope(False, "warehouse keyword lookup"), "rows": [], "missing": []}
    scopes = readable_scopes(org_id)
    with connect() as conn:
        rows = conn.all(f"SELECT * FROM kw_metrics WHERE scope IN ({_in(scopes)}) AND location_code = ? AND "
                        f"language_code = ? AND keyword IN ({_in(kws)})", (*scopes, location_code, language_code.lower(), *kws))
        hist = conn.all(f"SELECT keyword, year, month, search_volume, last_observed FROM kw_monthly WHERE scope IN ({_in(scopes)}) "
                        f"AND location_code = ? AND language_code = ? AND keyword IN ({_in(kws)})",
                        (*scopes, location_code, language_code.lower(), *kws))
    by_kw: Dict[str, List[Dict[str, Any]]] = {}
    for h in sorted(_newest(hist, lambda r: (r["keyword"], r["year"], r["month"])), key=lambda r: (r["year"], r["month"])):
        by_kw.setdefault(h["keyword"], []).append({"year": h["year"], "month": h["month"], "search_volume": h["search_volume"]})
    out = []
    for r in _newest(rows, lambda r: r["keyword"]):
        r.pop("scope", None)
        r["serp_features"] = json.loads(r["serp_features"]) if r.get("serp_features") else []
        r["monthly_history"] = by_kw.get(r["keyword"], [])
        out.append(r)
    found = {r["keyword"] for r in out}
    return {**_envelope(bool(out), "Dristik warehouse: last provider estimate seen, plus every month observed"),
            "rows": out, "missing": [k for k in kws if k not in found]}


def keyword_search(org_id: str, location_code: int, language_code: str, *, contains: Optional[str] = None,
                   min_volume: int = 0, limit: int = 100, offset: int = 0) -> Dict[str, Any]:
    """Browse the keywords this organization has researched (no provider call, no cost)."""
    limit = max(1, min(int(limit), 1000))
    scopes = readable_scopes(org_id)
    sql = (f"SELECT k.* FROM kw_metrics k JOIN org_access a ON a.org_id = ? AND a.dataset = 'keyword' "
           f"AND a.entity_key = k.keyword AND a.location_code = k.location_code "
           f"WHERE k.scope IN ({_in(scopes)}) AND k.location_code = ? AND k.language_code = ? "
           f"AND COALESCE(k.search_volume, 0) >= ?")
    params: List[Any] = [org_id, *scopes, location_code, language_code.lower(), max(0, int(min_volume))]
    if contains:
        sql += " AND k.keyword LIKE ?"
        params.append(f"%{_kw(contains)}%")
    with connect() as conn:
        rows = _newest(conn.all(sql, params), lambda r: r["keyword"])
        disc = conn.all(f"SELECT keyword, via, parent_keyword, last_observed FROM kw_discovered WHERE scope IN ({_in(scopes)}) "
                        f"AND location_code = ? AND language_code = ?" + (" AND keyword LIKE ?" if contains else "") +
                        " ORDER BY last_observed DESC LIMIT 200",
                        [*scopes, location_code, language_code.lower()] + ([f"%{_kw(contains)}%"] if contains else []))
    rows.sort(key=lambda r: (-(r.get("search_volume") or -1), r["keyword"]))
    page = rows[max(0, int(offset)):max(0, int(offset)) + limit]
    for r in page:
        r.pop("scope", None)
        r["serp_features"] = json.loads(r["serp_features"]) if r.get("serp_features") else []
    known = {r["keyword"] for r in rows}
    return {**_envelope(bool(rows or disc), "Keywords your organization has researched, with every observation kept"),
            "total": len(rows), "rows": page,
            "discovered_without_metrics": _newest([d for d in disc if d["keyword"] not in known], lambda r: r["keyword"])}


def ranking_history(org_id: str, domain: str, *, keyword: Optional[str] = None, location_code: Optional[int] = None,
                    days: int = 365) -> Dict[str, Any]:
    since = (_now() - timedelta(days=max(1, min(days, 3650)))).date().isoformat()
    scopes = readable_scopes(org_id)
    sql = (f"SELECT keyword, location_code, language_code, observed_date, position, url, etv FROM domain_rankings "
           f"WHERE scope IN ({_in(scopes)}) AND domain = ? AND observed_date >= ?")
    params: List[Any] = [*scopes, host(domain), since]
    if keyword:
        sql += " AND keyword = ?"
        params.append(_kw(keyword))
    if location_code:
        sql += " AND location_code = ?"
        params.append(int(location_code))
    with connect() as conn:
        raw = conn.all(sql + " LIMIT 50000", params)
    best: Dict[tuple, Dict[str, Any]] = {}
    for r in raw:
        k = (r["keyword"], r["location_code"], r["observed_date"])
        if k not in best or r["position"] < best[k]["position"]:
            best[k] = r
    rows = sorted(best.values(), key=lambda r: (r["keyword"], r["observed_date"]))
    series: Dict[tuple, List[Dict[str, Any]]] = {}
    by_date: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        series.setdefault((r["keyword"], r["location_code"]), []).append(
            {"date": r["observed_date"], "position": r["position"], "url": r["url"], "etv": r["etv"]})
        d = by_date.setdefault(r["observed_date"], {"date": r["observed_date"], "keywords": 0, "top3": 0, "top10": 0, "etv": 0.0})
        d["keywords"] += 1
        d["top3"] += 1 if r["position"] <= 3 else 0
        d["top10"] += 1 if r["position"] <= 10 else 0
        d["etv"] += r["etv"] or 0.0
    return {**_envelope(bool(rows), "Positions Dristik observed (ranked_keywords pulls and live SERP checks)"),
            "domain": host(domain), "timeline": sorted(by_date.values(), key=lambda x: x["date"]),
            "series": [{"keyword": k[0], "location_code": k[1], "points": v} for k, v in series.items()]}


def link_profile(org_id: str, domain: str, *, limit: int = 200) -> Dict[str, Any]:
    """Backlink profile from links Dristik has seen for this organization, plus Dristik's own verifications."""
    dom = host(domain)
    scopes = readable_scopes(org_id)
    with connect() as conn:
        hist = conn.all(f"SELECT observed_date, backlinks, referring_domains, domain_rank, spam_score, scope FROM "
                        f"domain_link_history WHERE scope IN ({_in(scopes)}) AND domain = ? ORDER BY observed_date",
                        (*scopes, dom))
        refs = _newest(conn.all(
            f"SELECT referring_domain, domain_rank, backlinks, spam_score, provider_first_seen, lost_date, first_observed, "
            f"last_observed FROM refdomain_edges WHERE scope IN ({_in(scopes)}) AND target_domain = ?", (*scopes, dom)),
            lambda r: r["referring_domain"])
        edges = _newest(conn.all(
            f"SELECT source_url, target_url, source_domain, anchor, dofollow, link_state, http_status, rel, last_verified, "
            f"data_classification, first_observed, last_observed FROM link_edges WHERE scope IN ({_in(scopes)}) "
            f"AND target_domain = ?", (*scopes, dom)), lambda r: (r["source_url"], r["target_url"]))
    refs.sort(key=lambda r: -(r.get("domain_rank") or -1))
    month_new: Dict[str, int] = {}
    for r in refs:
        m = (r["first_observed"] or "")[:7]
        month_new[m] = month_new.get(m, 0) + 1
    states: Dict[str, int] = {}
    for e in edges:
        states[e.get("link_state") or "unknown"] = states.get(e.get("link_state") or "unknown", 0) + 1
    seen_dates: Dict[str, Dict[str, Any]] = {}
    for h in hist:
        seen_dates.setdefault(h["observed_date"], h)
    found = bool(hist or refs or edges)
    return {**_envelope(found, "Links and referring domains Dristik has observed; grows with every lookup"),
            "domain": dom,
            "summary_history": [{k: v for k, v in h.items() if k != "scope"} for h in seen_dates.values()],
            "referring_domains": refs[:max(1, min(limit, 5000))],
            "observed": {"links": len(edges), "linking_domains": len({e["source_domain"] for e in edges}),
                         "by_state": states,
                         "independently_verified": sum(1 for e in edges if e.get("last_verified"))},
            "first_observed_by_month": [{"month": m, "new_referring_domains": n} for m, n in sorted(month_new.items())],
            "note": "Counts are what Dristik has collected so far, not the whole web. The provider summary history is the "
                    "full-index figure on each date it was fetched."}


def link_changes(org_id: str, domain: str, *, since: Optional[str] = None, days: int = 30) -> Dict[str, Any]:
    """New, lost, broken and changed links from the append-only observation history."""
    dom = host(domain)
    scopes = readable_scopes(org_id)
    start = since or (_now() - timedelta(days=max(1, min(days, 3650)))).isoformat()
    with connect() as conn:
        obs = conn.all(f"SELECT source_url, target_url, observed_at, link_state, http_status, anchor, dofollow, rel, "
                       f"data_classification FROM link_observations WHERE scope IN ({_in(scopes)}) AND target_domain = ? "
                       f"ORDER BY observed_at", (*scopes, dom))
    by_edge: Dict[tuple, List[Dict[str, Any]]] = {}
    for o in obs:
        by_edge.setdefault((o["source_url"], o["target_url"]), []).append(o)
    new, lost, broken, changed = [], [], [], []
    for (src, dst), hist in by_edge.items():
        before = [h for h in hist if h["observed_at"] < start]
        after = [h for h in hist if h["observed_at"] >= start]
        if not after:
            continue
        last = after[-1]
        prev = before[-1] if before else None
        row = {"source_url": src, "target_url": dst, "state": last["link_state"], "observed_at": last["observed_at"],
               "anchor": last["anchor"], "http_status": last["http_status"], "evidence": last["data_classification"]}
        if prev is None and len(after) == 1 and last["link_state"] == "live":
            new.append(row)
        elif last["link_state"] in ("lost", "missing") and (prev is None or prev["link_state"] not in ("lost", "missing")):
            lost.append(row)
        elif last["link_state"] == "broken":
            broken.append(row)
        elif prev is not None or len(after) > 1:
            changed.append({**row, "previous": {"state": (prev or after[0])["link_state"], "anchor": (prev or after[0])["anchor"]}})
    return {**_envelope(bool(obs), "Append-only link observations (provider pulls and Dristik verification)"),
            "domain": dom, "since": start, "new": new, "lost": lost, "broken": broken, "changed": changed,
            "counts": {"new": len(new), "lost": len(lost), "broken": len(broken), "changed": len(changed)}}


def link_intersect(org_id: str, target_domains: Sequence[str], exclude_domain: Optional[str] = None, *,
                   limit: int = 200) -> Dict[str, Any]:
    """Domains linking to several competitors (and not to you), from this organization's collected data."""
    targets = [t for t in dict.fromkeys(host(t) for t in target_domains) if t][:10]
    if not targets:
        return {**_envelope(False, "warehouse link intersect"), "rows": []}
    scopes = readable_scopes(org_id)
    with connect() as conn:
        rows = conn.all(f"SELECT referring_domain, target_domain, domain_rank FROM refdomain_edges "
                        f"WHERE scope IN ({_in(scopes)}) AND target_domain IN ({_in(targets)})", (*scopes, *targets))
        mine = {r["referring_domain"] for r in conn.all(
            f"SELECT referring_domain FROM refdomain_edges WHERE scope IN ({_in(scopes)}) AND target_domain = ?",
            (*scopes, host(exclude_domain)))} if exclude_domain else set()
    agg: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        a = agg.setdefault(r["referring_domain"], {"referring_domain": r["referring_domain"], "links_to": set(), "domain_rank": None})
        a["links_to"].add(r["target_domain"])
        if r["domain_rank"] is not None:
            a["domain_rank"] = max(a["domain_rank"] or 0, r["domain_rank"])
    need = 2 if len(targets) > 1 else 1
    out = [{"referring_domain": a["referring_domain"], "links_to": sorted(a["links_to"]), "competitor_count": len(a["links_to"]),
            "domain_rank": a["domain_rank"]}
           for a in agg.values() if len(a["links_to"]) >= need and a["referring_domain"] not in mine]
    out.sort(key=lambda x: (-x["competitor_count"], -(x["domain_rank"] or -1)))
    return {**_envelope(bool(out), "Owned referring-domain graph"), "targets": targets, "rows": out[:max(1, min(limit, 2000))]}


def ads_history(org_id: str, *, keyword: Optional[str] = None, advertiser: Optional[str] = None, days: int = 180,
                limit: int = 500) -> Dict[str, Any]:
    """Paid search ads Dristik saw on Google results pages (from this organization's SERP checks)."""
    if not (keyword or advertiser):
        raise ValueError("Give a keyword or an advertiser domain.")
    since = (_now() - timedelta(days=max(1, min(days, 3650)))).date().isoformat()
    scopes = readable_scopes(org_id)
    sql = (f"SELECT keyword, location_code, language_code, observed_date, advertiser_domain, position, title, description, url "
           f"FROM ad_observations WHERE scope IN ({_in(scopes)}) AND observed_date >= ?")
    params: List[Any] = [*scopes, since]
    if keyword:
        sql += " AND keyword = ?"
        params.append(_kw(keyword))
    if advertiser:
        sql += " AND advertiser_domain = ?"
        params.append(host(advertiser))
    with connect() as conn:
        rows = conn.all(sql + " ORDER BY observed_date DESC LIMIT ?", (*params, max(1, min(limit, 5000))))
    advertisers: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        a = advertisers.setdefault(r["advertiser_domain"], {"domain": r["advertiser_domain"], "sightings": 0, "keywords": set()})
        a["sightings"] += 1
        a["keywords"].add(r["keyword"])
    summary = sorted(({"domain": a["domain"], "sightings": a["sightings"], "keywords": len(a["keywords"])}
                      for a in advertisers.values()), key=lambda x: -x["sightings"])
    return {**_envelope(bool(rows), "Paid results Dristik saw in live Google SERP checks"), "rows": rows,
            "advertisers": summary,
            "note": "Only keywords Dristik checked are covered; an advertiser absent here may still advertise elsewhere."}


def stats(org_id: str) -> Dict[str, Any]:
    """Row counts this organization can read (its own, Dristik-observed and, if enabled, platform data)."""
    scopes = readable_scopes(org_id)
    with connect() as conn:
        counts = {t: conn.one(f"SELECT COUNT(*) AS n FROM {t} WHERE scope IN ({_in(scopes)})", scopes)["n"]
                  for t in TABLES if t != "shared_cache"}
        newest = conn.one(f"SELECT MAX(last_observed) AS at FROM kw_metrics WHERE scope IN ({_in(scopes)})", scopes) or {}
    return {"backend": "postgres" if is_postgres() else "sqlite", "tables": counts,
            "last_keyword_observed": newest.get("at"), "share_builtin_data": share_builtin_enabled()}
