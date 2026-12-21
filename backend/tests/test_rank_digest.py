"""Rank movement alerts (monitoring rules) and the ranking update email."""
from __future__ import annotations

import pytest

from app.research import rank_digest, rank_tracking
from app.workspace import monitoring
from app.workspace.store import get_registry
from tests.test_rank_tracking import SERPS, _setup, provider  # noqa: F401  (fixture re-export)

BEST_CRM_AT_15 = [{"type": "organic", "rank_group": 15, "domain": "acme.io", "url": "https://acme.io/crm"}]
PRICING_AT_8 = [{"type": "organic", "rank_group": 8, "domain": "acme.io", "url": "https://acme.io/pricing"}]


@pytest.fixture
def two_checks(provider, monkeypatch):  # noqa: F811
    """best crm: 4 -> 15 (drop, left the top 10). crm pricing: >100 -> 8 (new, entered the top 10)."""
    c, pid, org = _setup()
    assert rank_tracking.run_project(org, pid, force=True)["checked"] == 2
    monkeypatch.setitem(SERPS, "best crm", BEST_CRM_AT_15)
    monkeypatch.setitem(SERPS, "crm pricing", PRICING_AT_8)
    assert rank_tracking.run_project(org, pid, force=True)["checked"] == 2
    return c, pid, org, get_registry().get_project(org, pid)


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def fake_send(recipients, subject, html_body):
        sent.append({"to": recipients, "subject": subject, "html": html_body})
        return True, "resend"

    import app.reports.custom_reports as cr

    monkeypatch.setattr(cr, "_send_email_via_configured_transport", fake_send)
    return sent


def test_moves_compare_last_two_checks(two_checks):
    _, pid, org, _ = two_checks
    mv = {m["keyword"]: m for m in rank_tracking.moves(org, pid)}
    assert (mv["best crm"]["previous"], mv["best crm"]["current"], mv["best crm"]["change"]) == (4, 15, -11)
    assert (mv["crm pricing"]["previous"], mv["crm pricing"]["current"], mv["crm pricing"]["change"]) == (None, 8, 93)


def test_single_check_has_no_movement_and_rules_report_not_measured(provider):  # noqa: F811
    _, pid, org = _setup()
    rank_tracking.run_project(org, pid, force=True)
    assert rank_tracking.moves(org, pid) == []
    out = monitoring.evaluate(org, get_registry().get_project(org, pid), deliver=False)
    rank_checks = {ch["rule"]: ch["status"] for ch in out["checks"] if ch["rule"] in ("rank_drop", "lost_top10")}
    assert rank_checks == {"rank_drop": "NOT_MEASURED", "lost_top10": "NOT_MEASURED"}
    assert not [a for a in out["created"] if a["rule"] in ("rank_drop", "lost_top10")]


def test_rank_alerts_fire_once_per_check(two_checks):
    _, pid, org, project = two_checks
    out = monitoring.evaluate(org, project, deliver=False)
    by_rule = {a["rule"]: a for a in out["created"]}
    assert set(by_rule) >= {"rank_drop", "lost_top10"}
    drop = by_rule["rank_drop"]
    assert drop["title"] == "1 tracked keyword dropped in Google" and "4 → 15" in drop["detail"]
    assert [k["keyword"] for k in drop["evidence"]["keywords"]] == ["best crm"]
    assert "crm pricing" not in by_rule["lost_top10"]["detail"]  # it moved up, never was in the top 10
    again = monitoring.evaluate(org, project, deliver=False)
    assert not [a for a in again["created"] if a["rule"] in ("rank_drop", "lost_top10")]


def test_rank_drop_threshold_and_disable(two_checks):
    c, pid, org, project = two_checks
    monitoring.get_monitor_store().save_settings(org, pid, rules={"rank_drop": {"threshold": 20}, "lost_top10": {"enabled": False}})
    out = monitoring.evaluate(org, project, deliver=False)
    assert not [a for a in out["created"] if a["rule"] in ("rank_drop", "lost_top10")]


def test_digest_build_and_render(two_checks):
    _, pid, org, project = two_checks
    d = rank_digest.build(org, project)
    assert d["counts"] == {"compared": 2, "up": 1, "down": 1, "unchanged": 0, "entered_top10": 1, "left_top10": 1,
                           "new_ranking": 1, "lost_ranking": 0}
    assert d["gains"][0]["keyword"] == "crm pricing" and d["losses"][0]["keyword"] == "best crm"
    assert [i["keyword"] for i in d["ideas"]] == ["untracked"]  # saved, not tracked
    assert rank_digest.subject(d) == "Rankings for acme.io: 1 up, 1 down, 1 left the top 10"
    page = rank_digest.render_html(d)
    assert "Biggest drops" in page and "4 → <b>15</b>" in page and "Keyword ideas to track" in page


def test_digest_settings_api_validation(two_checks):
    c, pid, _, _ = two_checks
    base = f"/api/v1/projects/{pid}/rankings/digest"
    assert c.put(base, json={"enabled": True, "recipients": []}).status_code == 400
    assert c.put(base, json={"enabled": True, "recipients": ["not-an-email"]}).status_code == 400
    saved = c.put(base, json={"enabled": True, "recipients": ["SEO@Example.com", "seo@example.com"]}).json()
    assert saved["enabled"] and saved["recipients"] == ["seo@example.com"]
    got = c.get(base).json()
    assert got["settings"]["enabled"] and got["preview"]["counts"]["down"] == 1
    other, _, _ = _setup()
    assert other.get(base).status_code == 404
    assert other.put(base, json={"enabled": False}).status_code == 404


def test_scheduled_digest_sends_once_per_new_check(two_checks, outbox):
    c, pid, org, _ = two_checks
    assert rank_digest.send_all_due() == 0  # not enabled yet
    c.put(f"/api/v1/projects/{pid}/rankings/digest", json={"enabled": True, "recipients": ["seo@example.com"]})
    assert rank_digest.send_all_due() == 1
    assert outbox[-1]["to"] == ["seo@example.com"] and "1 up, 1 down" in outbox[-1]["subject"]
    assert rank_tracking.get_store().digest_settings(org, pid)["last_status"] == "SENT"
    assert rank_digest.send_all_due() == 0  # nothing checked since the last email
    rank_tracking.run_project(org, pid, force=True)
    assert rank_digest.send_all_due() == 0  # new check, but inside the tracking window


def test_send_now_test_recipient_does_not_mark(two_checks, outbox):
    c, pid, org, _ = two_checks
    url = f"/api/v1/projects/{pid}/rankings/digest/send"
    assert c.post(url, json={}).status_code == 400  # no saved recipients
    r = c.post(url, json={"recipients": ["me@example.com"]})
    assert r.status_code == 200 and r.json()["status"] == "SENT" and outbox[-1]["to"] == ["me@example.com"]
    assert rank_tracking.get_store().digest_settings(org, pid)["last_sent_at"] is None
    assert c.post(url, json={"recipients": ["bad"]}).status_code == 400
