"""
Crawl Orchestration & Operating Profiles — Enterprise Crawling & Ingestion (Phase 1.2)

Adaptive crawl scheduler with 4 operating profiles (Quick, Standard, Deep, Enterprise),
per-host rate-limiting, priority queues, and state checkpointing.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import logging

from app.crawl.url_discovery import DiscoveredUrl
from app.core.config import settings, data_path


class CrawlProfile(str, Enum):
    QUICK = "QUICK"             # 10–25 pages (rapid diagnostic)
    STANDARD = "STANDARD"       # 100–500 pages (standard commercial audit)
    DEEP = "DEEP"               # 500–2,500 pages (deep enterprise scan)
    ENTERPRISE = "ENTERPRISE"   # 2,500–10,000+ pages (full catalog audit)
    FULL_SITE = "FULL_SITE"     # Complete domain boundary scan up to FULL_SITE_MAX_PAGES


class RobotsPolicy(str, Enum):
    OBEY = "OBEY"
    WARN = "WARN"
    IGNORE = "IGNORE"


def coerce_crawl_profile(profile: Any) -> CrawlProfile:
    """Turn an API profile name into a CrawlProfile.

    Audits store names such as "standard" and "full_site". Those are strings,
    and reading .value on them raises AttributeError during the crawl.
    """
    if isinstance(profile, CrawlProfile):
        return profile
    raw = str(profile or "").strip().upper().replace("-", "_").replace(" ", "_")
    aliases = {
        "FULL": CrawlProfile.FULL_SITE,
        "ALL": CrawlProfile.FULL_SITE,
        "0": CrawlProfile.FULL_SITE,
    }
    if raw in aliases:
        return aliases[raw]
    try:
        return CrawlProfile(raw)
    except ValueError:
        return CrawlProfile.STANDARD


@dataclass
class CrawlBudgetConfig:
    profile: CrawlProfile = CrawlProfile.STANDARD
    max_pages: int = 500
    max_concurrency: int = 5
    requests_per_second: float = 5.0
    timeout_seconds: float = 15.0
    max_redirects: int = 5
    respect_robots_txt: RobotsPolicy = RobotsPolicy.OBEY
    crawl_delay_seconds: float = 0.2
    retry_limit: int = 3
    retry_backoff_factor: float = 1.5
    excluded_path_regexes: List[str] = field(default_factory=list)

    @classmethod
    def from_profile(cls, profile: CrawlProfile, **overrides: Any) -> "CrawlBudgetConfig":
        profile = coerce_crawl_profile(profile)
        full_site_cap = int(getattr(settings, "FULL_SITE_MAX_PAGES", 10000) or 10000)
        profile_budgets = {
            CrawlProfile.QUICK: 25,
            CrawlProfile.STANDARD: 250,
            CrawlProfile.DEEP: 1500,
            CrawlProfile.ENTERPRISE: 5000,
            CrawlProfile.FULL_SITE: full_site_cap,
        }
        concurrency = 3 if profile == CrawlProfile.QUICK else (8 if profile in (CrawlProfile.ENTERPRISE, CrawlProfile.FULL_SITE) else 5)
        cfg = cls(
            profile=profile,
            max_pages=profile_budgets.get(profile, 250),
            max_concurrency=concurrency,
            requests_per_second=2.0 if profile == CrawlProfile.QUICK else 5.0,
        )
        for k, v in overrides.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)
        return cfg


class PriorityCrawlQueue:
    """
    Tiered queue prioritizing Homepage (0) -> High-Intent Commercial (1) -> Content (2) -> Utility (3).
    """

    def __init__(self):
        self._queues: Dict[int, List[DiscoveredUrl]] = {0: [], 1: [], 2: [], 3: []}
        self._queued_hashes: Set[str] = set()

    def push(self, url: DiscoveredUrl) -> bool:
        if url.url_hash in self._queued_hashes:
            return False
        tier = max(0, min(3, url.priority_tier))
        self._queues[tier].append(url)
        self._queued_hashes.add(url.url_hash)
        return True

    def pop(self) -> Optional[DiscoveredUrl]:
        for tier in (0, 1, 2, 3):
            if self._queues[tier]:
                return self._queues[tier].pop(0)
        return None

    def __len__(self) -> int:
        return sum(len(q) for q in self._queues.values())

    def contains(self, url_hash: str) -> bool:
        return url_hash in self._queued_hashes


_log = logging.getLogger(__name__)
_CHECKPOINT_SQL = ("CREATE TABLE IF NOT EXISTS crawl_checkpoints (run_id TEXT PRIMARY KEY, state_json TEXT NOT NULL, "
                   "updated_at REAL NOT NULL)")


def _checkpoint_db_path() -> str:
    return os.getenv("CRAWL_CHECKPOINT_DB") or data_path("crawl_checkpoints.db")


def save_checkpoint_db(run_id: str, state_json: str) -> None:
    from app.db.compat import connect as db_connect

    conn = db_connect(_checkpoint_db_path(), timeout=15)
    try:
        conn.execute(_CHECKPOINT_SQL)
        conn.execute("INSERT INTO crawl_checkpoints (run_id, state_json, updated_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(run_id) DO UPDATE SET state_json = excluded.state_json, updated_at = excluded.updated_at",
                     (run_id, state_json, time.time()))
        conn.commit()
    finally:
        conn.close()


def load_checkpoint_db(run_id: str) -> Optional[str]:
    from app.db.compat import connect as db_connect

    conn = db_connect(_checkpoint_db_path(), timeout=15)
    try:
        conn.execute(_CHECKPOINT_SQL)
        row = conn.execute("SELECT state_json FROM crawl_checkpoints WHERE run_id = ?", (run_id,)).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


class CrawlScheduler:
    """
    Manages rate-limiting, concurrency, robots rules, exclusions, and state checkpoints.
    """

    def __init__(self, run_id: str, config: CrawlBudgetConfig, checkpoint_dir: Optional[Path] = None):
        self.run_id = run_id
        self.config = config
        self.checkpoint_dir = checkpoint_dir or Path(data_path("runs", run_id))
        self.queue = PriorityCrawlQueue()
        self.crawled_urls: Set[str] = set()
        self.failed_urls: Dict[str, str] = {}
        self.excluded_urls: Set[str] = set()
        self.last_request_time: float = 0.0
        self.semaphore = asyncio.Semaphore(config.max_concurrency)
        self.is_cancelled: bool = False

    def is_path_excluded(self, url: str) -> bool:
        """Evaluates user-configured regex exclusions."""
        for pattern in self.config.excluded_path_regexes:
            if re.search(pattern, url, re.IGNORECASE):
                return True
        return False

    def schedule_url(self, url: DiscoveredUrl) -> bool:
        if len(self.crawled_urls) + len(self.queue) >= self.config.max_pages:
            return False
        if self.is_path_excluded(url.normalized_url):
            self.excluded_urls.add(url.normalized_url)
            return False
        return self.queue.push(url)

    async def throttle(self):
        """Enforces per-host rate limit and crawl-delay."""
        min_interval = max(
            1.0 / self.config.requests_per_second if self.config.requests_per_second > 0 else 0.2,
            self.config.crawl_delay_seconds
        )
        elapsed = time.time() - self.last_request_time
        if elapsed < min_interval:
            await asyncio.sleep(min_interval - elapsed)
        self.last_request_time = time.time()

    def apply_backoff(self, status_code: int):
        """Backs off concurrency and increases delay when rate-limited (HTTP 429 / 503)."""
        if status_code in (429, 503):
            self.config.crawl_delay_seconds = min(10.0, max(0.5, self.config.crawl_delay_seconds * 2.0))
            self.config.requests_per_second = max(0.5, self.config.requests_per_second * 0.5)

    def recover_rate(self):
        """Gradually relaxes crawl delay back toward nominal values after successful batches."""
        if self.config.crawl_delay_seconds > 0.2:
            self.config.crawl_delay_seconds = max(0.2, self.config.crawl_delay_seconds * 0.9)
        if self.config.requests_per_second < 5.0:
            self.config.requests_per_second = min(5.0, self.config.requests_per_second * 1.1)

    def checkpoint_state(self, discovered_urls: Optional[List[str]] = None) -> Dict[str, Any]:
        """Saves current scheduler state for inspection or resumption."""
        queued_urls = []
        for tier in (0, 1, 2, 3):
            for u in self.queue._queues.get(tier, []):
                queued_urls.append(u.model_dump() if hasattr(u, "model_dump") else str(u))

        state = {
            "run_id": self.run_id,
            "profile": self.config.profile.value if isinstance(self.config.profile, CrawlProfile) else str(self.config.profile),
            "crawled_count": len(self.crawled_urls),
            "crawled_urls": list(self.crawled_urls),
            "queued_count": len(self.queue),
            "queued_urls": queued_urls,
            "failed_count": len(self.failed_urls),
            "failed_urls": self.failed_urls,
            "excluded_count": len(self.excluded_urls),
            "excluded_urls": list(self.excluded_urls),
            "discovered_urls": discovered_urls or [],
            "timestamp": time.time(),
        }
        # Shared database first: a retry may run on another worker host, where a local file does not exist.
        payload = json.dumps(state)
        try:
            save_checkpoint_db(self.run_id, payload)
        except Exception as exc:
            _log.warning("Crawl checkpoint for %s not saved to the database: %s", self.run_id, type(exc).__name__)
        try:
            self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
            (self.checkpoint_dir / "crawl_checkpoint.json").write_text(payload)
        except Exception as exc:
            _log.debug("Crawl checkpoint file for %s not written: %s", self.run_id, type(exc).__name__)
        return state

    def restore_from_checkpoint(self, checkpoint_path: Optional[Path] = None) -> bool:
        """Restores queue and crawled state from a saved checkpoint file."""
        raw_text: Optional[str] = None
        if checkpoint_path is None:
            try:
                raw_text = load_checkpoint_db(self.run_id)
            except Exception as exc:
                _log.warning("Crawl checkpoint for %s not read from the database: %s", self.run_id, type(exc).__name__)
        if raw_text is None:
            target_path = checkpoint_path or (self.checkpoint_dir / "crawl_checkpoint.json")
            if not target_path.exists():
                return False
            raw_text = target_path.read_text(encoding="utf-8")
        try:
            raw = json.loads(raw_text)
            self.crawled_urls = set(raw.get("crawled_urls", []))
            self.failed_urls = dict(raw.get("failed_urls", {}))
            self.excluded_urls = set(raw.get("excluded_urls", []))
            for item in raw.get("queued_urls", []):
                if isinstance(item, dict):
                    u = DiscoveredUrl.model_validate(item)
                    self.queue.push(u)
            return True
        except Exception:
            return False

    def cancel(self):
        self.is_cancelled = True
