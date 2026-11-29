"""Scoring gates and AI-crawler checks must use measured facts, not substring matches."""
from __future__ import annotations

from types import SimpleNamespace

from app.domain.scoring.engine import _indexation_gate_facts


def _page(url, status=200, robots_meta=None, x_robots=None):
    return SimpleNamespace(url=url, status_code=status, robots_meta=robots_meta, x_robots_tag=x_robots)


def _manifest(robots=""):
    return SimpleNamespace(robots_txt_content=robots)


def test_partial_disallow_is_not_sitewide():
    facts = _indexation_gate_facts([_page("https://a.com/")], _manifest("User-agent: *\nDisallow: /wp-admin/\n"))
    assert facts["disallow_all"] is False


def test_disallow_all_detected_for_googlebot_group():
    facts = _indexation_gate_facts([_page("https://a.com/")], _manifest("User-agent: *\nDisallow: /\n"))
    assert facts["disallow_all"] is True


def test_single_noindex_page_is_not_sitewide():
    pages = [_page("https://a.com/"), _page("https://a.com/old", robots_meta="noindex, follow")]
    assert _indexation_gate_facts(pages, _manifest())["sitewide_noindex"] is False


def test_homepage_noindex_is_catastrophic():
    pages = [_page("https://a.com/", x_robots="noindex"), _page("https://a.com/p")]
    assert _indexation_gate_facts(pages, _manifest())["sitewide_noindex"] is True


def test_homepage_5xx_uses_status_code_not_title_digits():
    assert _indexation_gate_facts([_page("https://a.com/", status=200)], _manifest())["homepage_5xx"] is False
    assert _indexation_gate_facts([_page("https://a.com/", status=503), _page("https://a.com/x")], _manifest())["homepage_5xx"] is True


def test_ai_bot_checks_use_the_spec_parser():
    from app.crawl.robots import sitewide_disallow
    robots = "User-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nDisallow: /admin/\n"
    assert sitewide_disallow(robots, "GPTBot") is True
    assert sitewide_disallow(robots, "ClaudeBot") is False
