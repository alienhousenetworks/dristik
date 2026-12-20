"""Focused tests for competitor-gap features implemented across backend modules."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest

from app.agent_pages import edge
from app.ai_visibility import engines
from app.ask_ai.schemas import ApprovalCreateRequest, AskAiAttachment, AskAiChatRequest
from app.crawler_telemetry import analytics as ct_analytics, parsers as ct_parsers, store as ct_store
from app.enterprise_integrations import bi_feeds
from app.geo.adapters.registry import get_adapter
from app.research import youtube
from app.workflows import catalog as wf_catalog, validate as wf_validate


def test_mistral_and_qwen_engines_registered_and_fail_closed(monkeypatch):
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    monkeypatch.delenv("AI_CITATION_MISTRAL_API_KEY", raising=False)
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("AI_CITATION_QWEN_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    assert "mistral" in engines.ENGINES and engines.ENGINES["mistral"].supported
    assert "qwen" in engines.ENGINES and engines.ENGINES["qwen"].supported

    m = get_adapter("mistral")
    q = get_adapter("qwen")
    assert m is not None and not m.is_configured()
    assert q is not None and not q.is_configured()

    res_m = asyncio.run(m.execute_query("test prompt"))
    res_q = asyncio.run(q.execute_query("test prompt"))
    assert res_m.status_code == 401 and not res_m.is_live
    assert res_q.status_code == 401 and not res_q.is_live


def test_odata_filter_supports_or_contains_startswith_endswith():
    conds = bi_feeds.parse_filter(
        "(ai_engine eq 'chatgpt' or ai_engine eq 'perplexity') and contains(prompt, 'pricing') and startswith(country, 'U')",
        "citations",
    )
    rows = [
        {"ai_engine": "chatgpt", "prompt": "Best pricing tools", "country": "US"},
        {"ai_engine": "perplexity", "prompt": "Enterprise pricing", "country": "UK"},
        {"ai_engine": "claude", "prompt": "Best pricing tools", "country": "US"},
        {"ai_engine": "chatgpt", "prompt": "Support review", "country": "US"},
    ]
    out = bi_feeds.apply_filter(rows, conds)
    assert len(out) == 2
    assert {r["ai_engine"] for r in out} == {"chatgpt", "perplexity"}

    with pytest.raises(bi_feeds.FeedError):
        bi_feeds.parse_filter("contains(unknown_col, 'x')", "citations")


def test_akamai_edgeworker_script_generation():
    out = edge.script("akamai", "https://api.dristik.ai", {"edge_timeout_ms": 1200})
    assert out["platform"] == "akamai"
    assert out["filename"] == "main.js"
    assert "responseProvider" in out["code"]
    assert "PMUSER_AXP_KEY" in out["code"]


def test_akamai_and_wordpress_telemetry_parsers():
    ak_line = json.dumps({
        "reqTimeSec": "2026-12-19T12:00:00Z",
        "reqHost": "example.com",
        "reqMethod": "GET",
        "reqPath": "/pricing",
        "statusCode": 200,
        "bytes": 4200,
        "UA": "GPTBot/1.0",
        "cliIP": "20.15.240.64",
        "turnAroundTimeMSec": 85,
        "cacheStatus": "1",
        "reqId": "ak-1",
    })
    ak_res = list(ct_parsers.parse("akamai", [ak_line]))
    assert len(ak_res) == 1 and ak_res[0][2] is None
    assert ak_res[0][1]["path"] == "/pricing" and ak_res[0][1]["cache"] == "hit"

    wp_line = json.dumps({
        "timestamp": "2026-12-19T12:05:00Z",
        "host": "example.com",
        "method": "GET",
        "request_uri": "/docs/api?v=2",
        "status": 200,
        "bytes": 3100,
        "user_agent": "PerplexityBot/1.0",
        "remote_addr": "1.2.3.4",
        "duration_ms": 42.5,
    })
    wp_res = list(ct_parsers.parse("wordpress", [wp_line]))
    assert len(wp_res) == 1 and wp_res[0][2] is None
    assert wp_res[0][1]["path"] == "/docs/api" and wp_res[0][1]["query"] == "v=2"


def test_workflow_slack_and_cms_nodes_validate():
    assert "slack_message" in wf_catalog.NODE_TYPES
    assert "cms_publish" in wf_catalog.NODE_TYPES
    graph = {
        "nodes": [
            {"id": "start", "type": "trigger", "name": "Start", "config": {"mode": "manual", "inputs": []}},
            {"id": "slk", "type": "slack_message", "name": "Notify", "config": {"channel": "#seo", "message": "Done {{project.name}}"}},
            {"id": "cms", "type": "cms_publish", "name": "Stage", "config": {"platform": "wordpress", "title": "Guide", "body": "# Hi", "mode": "draft", "require_approval": True}},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "slk", "port": "out"},
            {"id": "e2", "source": "slk", "target": "cms", "port": "out"},
        ],
    }
    res = wf_validate.validate(graph)
    assert res["valid"], res["errors"]


def test_youtube_timestamp_parser():
    assert youtube.parse_youtube_seconds("90") == 90
    assert youtube.parse_youtube_seconds("1m30s") == 90
    assert youtube.parse_youtube_seconds("1h2m3s") == 3723
    assert youtube.parse_youtube_seconds("bad") is None


def test_ask_ai_attachments_and_staged_approval_schemas():
    req = AskAiChatRequest(
        message="Summarize attached notes",
        attachments=[AskAiAttachment(name="brief.md", mime_type="text/markdown", content_text="# Brief\nKey points")],
    )
    assert len(req.attachments) == 1
    ap = ApprovalCreateRequest(action_type="create_content_draft", title="Draft pricing guide", permission_level="level_2_workspace")
    assert ap.action_type == "create_content_draft"


def test_crawl_vs_citations_join(tmp_path, monkeypatch):
    from app.ai_visibility import store as aiv_store

    db_file = str(tmp_path / "join_test.db")
    monkeypatch.setattr(ct_store, "db_path", lambda: db_file)
    monkeypatch.setattr(aiv_store, "db_path", lambda: db_file)
    ct_store._ready.clear()

    now = datetime.now(timezone.utc).isoformat()
    day = now[:10]
    with ct_store.connect() as c:
        c.execute(
            """INSERT INTO ct_events (event_id, org_id, project_id, source_id, batch_id, line_no, dedupe_key, provider,
               ts, day, host, method, path, query, url_key, status, bytes, latency_ms, cache, waf, ip, ua, bot, operator,
               ai, intent, confidence, evidence_json, verification)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("ev1", "o1", "p1", "s1", "b1", 1, "dk1", "cloudflare", now, day, "example.com", "GET", "/pricing", "",
             "example.com/pricing", 200, 1000, 50.0, "hit", 0, "1.1.1.1", "GPTBot", "GPTBot", "OpenAI", 1,
             "RETRIEVAL", 0.9, "[]", "VERIFIED_IP"),
        )
        c.execute(
            """INSERT INTO ct_events (event_id, org_id, project_id, source_id, batch_id, line_no, dedupe_key, provider,
               ts, day, host, method, path, query, url_key, status, bytes, latency_ms, cache, waf, ip, ua, bot, operator,
               ai, intent, confidence, evidence_json, verification)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("ev2", "o1", "p1", "s1", "b1", 2, "dk2", "cloudflare", now, day, "example.com", "GET", "/blog", "",
             "example.com/blog", 200, 1000, 50.0, "hit", 0, "1.1.1.1", "GPTBot", "GPTBot", "OpenAI", 1,
             "RETRIEVAL", 0.9, "[]", "VERIFIED_IP"),
        )
        c.execute(
            """INSERT INTO ct_events (event_id, org_id, project_id, source_id, batch_id, line_no, dedupe_key, provider,
               ts, day, host, method, path, query, url_key, status, bytes, latency_ms, cache, waf, ip, ua, bot, operator,
               ai, intent, confidence, evidence_json, verification)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("ev3", "o1", "p1", "s1", "b1", 3, "dk3", "cloudflare", now, day, "example.com", "GET", "/broken", "",
             "example.com/broken", 500, 200, 80.0, "miss", 0, "1.1.1.1", "GPTBot", "GPTBot", "OpenAI", 1,
             "RETRIEVAL", 0.9, "[]", "VERIFIED_IP"),
        )
    with aiv_store.connect() as c:
        for cid, u in [("c1", "https://example.com/pricing"), ("c2", "https://example.com/broken"), ("c3", "https://example.com/uncrawled")]:
            c.execute(
                """INSERT INTO ai_visibility_citations (citation_id, org_id, project_id, observation_id, prompt_id,
                   engine_key, location_key, observed_at, url, canonical_url, canonical_status, domain, state,
                   retrieval_state, ownership)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (cid, "o1", "p1", "obs1", "pr1", "chatgpt_search", "US||en", now, u, u, "ok", "example.com",
                 "cited_inline", "observed", "owned"),
            )

    res = ct_analytics.crawl_vs_citations("o1", "p1", ct_analytics.Filters(days=30))
    assert res["totals"]["crawled_and_cited"] == 1
    assert res["totals"]["cited_with_crawl_errors"] == 1
    assert res["totals"]["crawled_not_cited"] == 1
    assert res["totals"]["cited_not_crawled"] == 1
