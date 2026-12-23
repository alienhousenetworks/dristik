"""Features that failed silently because they imported names that do not exist."""
import ast
import importlib
import shutil
import smtplib
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
# Not reached by the application (only by tests); they fail closed when the import is missing.
UNWIRED = {("cro/integrations/manager.py", "get_behavior_snapshot_for_org"),
           ("domain/ai/evidence_verifier.py", "app.domain.business.applicability")}


def test_every_app_import_resolves():
    """Imports inside functions and try blocks too: a wrong name there disables a feature without an error."""
    import app.main  # noqa: F401  registers the compatibility aliases

    bad = []
    for path in APP.rglob("*.py"):
        rel = path.relative_to(APP).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom) or node.level or not (node.module or "").startswith("app."):
                continue
            try:
                module = importlib.import_module(node.module)
            except ModuleNotFoundError:
                bad.append((rel, node.module))
                continue
            for alias in node.names:
                if alias.name == "*" or hasattr(module, alias.name):
                    continue
                try:
                    importlib.import_module(f"{node.module}.{alias.name}")
                except ModuleNotFoundError:
                    bad.append((rel, alias.name))
    assert set(bad) - UNWIRED == set()


def test_ask_ai_sees_connected_integrations(monkeypatch):
    from app.ask_ai.capabilities import _connected_integrations, _integration_connected
    from app.connectors import store
    from app.domain.enums import ConnectorType
    from app.domain.models import Integration

    row = Integration(integration_id="i1", org_id="org_a1", provider=ConnectorType.GOOGLE_SEARCH_CONSOLE, name="GSC",
                      target_url="https://a.example", created_at="2026-01-01T00:00:00Z")
    monkeypatch.setattr(store.connector_store, "list_integrations", lambda org_id=None: [row] if org_id == "org_a1" else [])
    assert _integration_connected(_connected_integrations("org_a1"), "search_console")
    assert _connected_integrations("org_b1") == {}


def test_ask_ai_lists_specialist_agents():
    from app.ask_ai.context import discover_specialist_agents

    agents = discover_specialist_agents()
    assert agents and all(a["agent_id"] and a["pillar"] for a in agents)


def test_report_email_is_sent_as_html_to_each_recipient(monkeypatch):
    from app.core import notifications
    from app.reports.custom_reports import _send_email_via_configured_transport

    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): ...
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self): ...
        def has_extn(self, name): return False
        def login(self, *a): ...
        def send_message(self, m): sent.append(m)

    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    for key, value in {"SMTP_HOST": "mail.example", "SMTP_FROM": "reports@example.com", "SMTP_PORT": 587}.items():
        monkeypatch.setattr(notifications.settings, key, value)
    assert _send_email_via_configured_transport(["a@x.example", "b@x.example"], "Report", "<b>Hi</b>") == (True, "smtp")
    assert [m["To"] for m in sent] == ["a@x.example", "b@x.example"]
    assert "<b>Hi</b>" in sent[0].get_body(("html",)).get_content()

    monkeypatch.setattr(notifications.settings, "SMTP_HOST", "")
    assert _send_email_via_configured_transport(["a@x.example"], "Report", "x") == (False, "smtp_not_configured")


@pytest.mark.parametrize("lcp,status", [(2500, "good"), (4000, "needs_improvement"), (4001, "poor")])
def test_lcp_rating(lcp, status):
    from app.seo.analyzers.lcp_subparts import analyze_lcp_subparts

    assert analyze_lcp_subparts(lcp_ms=lcp)["status"] == status


def test_lcp_bottleneck_is_named_only_when_fully_measured():
    from app.seo.analyzers.lcp_subparts import analyze_lcp_subparts

    parts = {"ttfb_ms": 300, "resource_load_delay_ms": 2600, "resource_load_duration_ms": 400}
    assert analyze_lcp_subparts(lcp_ms=4500, **parts)["primary_bottleneck"] == "not measured"
    full = analyze_lcp_subparts(lcp_ms=4500, element_render_delay_ms=1200, **parts)
    assert "load delay" in full["primary_bottleneck"] and "preload" in full["recommendation"]


@pytest.mark.asyncio
async def test_rank_signal_judge_asks_the_configured_model(monkeypatch):
    from app.core.inference.model_router import ModelRouter
    from app.geo.rank_signal.runner import RankSignalRunner

    async def answer(self, *a, **k):
        return {"text": "A", "error": None, "provider": "p", "model": "m"}

    monkeypatch.setattr(ModelRouter, "generate_prose_detailed", answer)
    choice, _ = await RankSignalRunner()._default_judge("shoes", "one", "two", "")
    assert choice == "A"


def test_enterprise_schema_survives_a_removed_data_folder(tmp_path):
    from app.db.compat import connect
    from app.db.enterprise_schema import init_enterprise_schema

    db = tmp_path / "d" / "e.db"
    init_enterprise_schema(str(db))
    shutil.rmtree(db.parent, ignore_errors=True)
    init_enterprise_schema(str(db))
    conn = connect(str(db))
    try:
        assert conn.execute("SELECT COUNT(*) FROM enterprise_scim_groups").fetchone()[0] == 0
    finally:
        conn.close()
