"""The live-audit iframe: an audited site's scripts must never run with Dristik's origin."""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.audits import visuals
from app.identity.deps import get_current_user

URL = "/analyses/run_1/pages/render"


@pytest.fixture
def site(monkeypatch):
    reply = {"status": 200, "text": "<html><head><title>x</title></head><body><header>Hi</header></body></html>",
             "type": "text/html; charset=utf-8"}

    def handler(request):
        return httpx.Response(reply["status"], text=reply["text"], headers={"content-type": reply["type"]})

    monkeypatch.setattr(visuals, "require_analysis", lambda *a, **k: SimpleNamespace(website_url="https://acme.com"))
    monkeypatch.setattr(visuals, "safe_async_client",
                        lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(handler), **kw))
    app = FastAPI()
    app.include_router(visuals.router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace()
    return TestClient(app), reply


def test_page_is_sandboxed_without_same_origin(site):
    client, _ = site
    res = client.get(URL)
    policy = res.headers["content-security-policy"]
    assert "sandbox allow-scripts" in policy
    assert "allow-same-origin" not in policy
    assert "DRISTIK_FRAME_READY" in res.text


def test_base_tag_goes_in_head_not_header_and_is_escaped(site):
    client, reply = site
    reply["text"] = "<html><body><header>Hi</header></body></html>"
    res = client.get(URL, params={"url": 'https://acme.com/?q="><script>x</script>'})
    assert "<header>Hi" in res.text
    assert '"><script>x' not in res.text


@pytest.mark.parametrize("status,kind,expected", [(403, "text/html", 502), (200, "application/pdf", 415)])
def test_unrenderable_pages_are_errors(site, status, kind, expected):
    client, reply = site
    reply.update(status=status, type=kind)
    assert client.get(URL).status_code == expected


def test_other_domains_are_refused(site):
    client, _ = site
    assert client.get(URL, params={"url": "https://evil.com/"}).status_code == 403
