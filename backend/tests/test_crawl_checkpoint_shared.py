"""Crawl checkpoints survive a worker move: the retry host has no local file, only the shared database."""
from __future__ import annotations

import shutil

from app.crawl.orchestration import CrawlBudgetConfig, CrawlProfile, CrawlScheduler
from app.crawl.url_discovery import DiscoveredUrl


def _url(path: str) -> DiscoveredUrl:
    u = f"https://acme.io{path}"
    return DiscoveredUrl(raw_url=u, normalized_url=u, url_hash=path, discovery_source="INTERNAL_LINK")


def test_checkpoint_restores_on_another_host_without_local_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CRAWL_CHECKPOINT_DB", str(tmp_path / "crawl_checkpoints.db"))
    cfg = CrawlBudgetConfig.from_profile(CrawlProfile.STANDARD, max_pages=50)
    a = CrawlScheduler(run_id="run_x", config=cfg, checkpoint_dir=tmp_path / "host_a")
    a.crawled_urls = {"https://acme.io/", "https://acme.io/a"}
    a.failed_urls = {"https://acme.io/broken": "HTTP 500"}
    a.schedule_url(_url("/b"))
    a.checkpoint_state(discovered_urls=["https://acme.io/b"])
    shutil.rmtree(tmp_path / "host_a")  # worker A's disk is gone

    b = CrawlScheduler(run_id="run_x", config=cfg, checkpoint_dir=tmp_path / "host_b")
    assert b.restore_from_checkpoint() is True
    assert b.crawled_urls == a.crawled_urls and b.failed_urls == {"https://acme.io/broken": "HTTP 500"}
    assert len(b.queue) == 1


def test_no_checkpoint_returns_false(tmp_path, monkeypatch):
    monkeypatch.setenv("CRAWL_CHECKPOINT_DB", str(tmp_path / "crawl_checkpoints.db"))
    cfg = CrawlBudgetConfig.from_profile(CrawlProfile.STANDARD, max_pages=50)
    assert CrawlScheduler(run_id="run_none", config=cfg, checkpoint_dir=tmp_path / "x").restore_from_checkpoint() is False
