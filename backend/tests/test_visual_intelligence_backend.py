"""Comprehensive backend verification tests for Live Audit Studio & Visual Website Intelligence."""
from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from app.api.routes.audits import visuals as visuals_route
from app.crawl.analyzers.sections import attach_visual_geometry
from app.crawl.crawler import CrawlerService
from app.crawl.visual_snapshots import VisualSnapshotStore, page_url_hash
from app.domain.models import CopySection, FindingEvidence, PageEvidence, PageSection
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user
from app.orchestration.execution_events import ExecutionEventStore
from app.reports.five_point_card_renderer import render_five_point_finding_card
from app.reports.visual_anchor import attach_visual_anchors


def _make_png_bytes(width: int = 1440, height: int = 2400) -> bytes:
    img = Image.new("RGB", (width, height), color=(240, 244, 248))
    # Paint distinct colored bands for hero, pricing, and footer
    for y in range(0, min(600, height)):
        for x in range(0, min(200, width)):
            img.putpixel((x, y), (30, 64, 175))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_visual_snapshot_store_cropping_versioning_and_security(tmp_path: Path):
    store = VisualSnapshotStore("audit_vis_001", storage_root=tmp_path / "visuals")
    # Simulate 2x Retina screenshot (2880x4800) for a 1440x2400 CSS document
    png_2x = _make_png_bytes(2880, 4800)

    m1 = store.save_page_capture(
        url="https://example.com/pricing/",
        full_image_bytes=png_2x,
        viewport_width=1440,
        viewport_height=900,
        document_width=1440,
        document_height=2400,
        section_boxes=[
            {
                "section_id": "sec_hero",
                "role": "hero",
                "heading": "Simple Pricing",
                "selector": "section#hero",
                "bbox": {"x": 0, "y": 0, "width": 1440, "height": 500},
                "match_method": "exact_selector",
                "match_confidence": "exact",
            },
            {
                "section_id": "sec_pricing",
                "role": "pricing",
                "heading": "Choose Your Plan",
                "selector": "section#pricing",
                "bbox": {"x": 0, "y": 600, "width": 1440, "height": 800},
                "match_method": "exact_selector",
                "match_confidence": "exact",
            },
        ],
    )
    assert m1["capture_status"] == "completed"
    assert m1["screenshot_width"] == 2880
    assert m1["screenshot_height"] == 4800
    assert len(m1["sections"]) == 2
    assert "full.webp" in m1["asset_sha256"]
    assert "viewport.webp" in m1["asset_sha256"]
    assert "sections/sec_hero.webp" in m1["asset_sha256"]

    # Second capture of same URL creates a new capture_id without overwriting the first
    m2 = store.save_page_capture(
        url="https://example.com/pricing",
        full_image_bytes=png_2x,
        viewport_width=1440,
        viewport_height=900,
        document_width=1440,
        document_height=2400,
    )
    assert m2["capture_id"] != m1["capture_id"]
    p_hash = page_url_hash("https://example.com/pricing")
    assert len(store.list_page_captures(p_hash)) == 2

    # Valid asset resolves; path traversal and bad IDs are rejected
    assert store.resolve_asset_path(p_hash, m1["capture_id"], "sections/sec_hero.webp") is not None
    assert store.resolve_asset_path(p_hash, m1["capture_id"], "../manifest.json") is None
    assert store.resolve_asset_path(p_hash, m1["capture_id"], "sections/../../etc/passwd") is None
    assert store.resolve_asset_path("badhash", m1["capture_id"], "full.webp") is None
    assert store.resolve_asset_path(p_hash, "badcap", "full.webp") is None
    assert store.resolve_asset_path(p_hash, m1["capture_id"], "sections/evil.exe") is None


def test_section_geometry_matching_and_element_ownership(tmp_path: Path):
    store = VisualSnapshotStore("audit_sec_002", storage_root=tmp_path / "visuals")
    sections = [
        PageSection(section_id="sec_01", section_role="hero", dom_tag="section", heading_text="Build Faster", selector="section#hero"),
        PageSection(section_id="sec_02", section_role="faq", dom_tag="section", heading_text="Frequently Asked Questions", selector="section.unknown"),
        PageSection(section_id="sec_03", section_role="about", dom_tag="div", heading_text="Unmatched Hidden Section", selector="div.missing"),
    ]
    visual_bundle = {
        "capture_status": "completed",
        "viewport_width": 1440,
        "viewport_height": 900,
        "document_width": 1440,
        "document_height": 2200,
        "full_png": _make_png_bytes(1440, 2200),
        "dom_boxes": [
            {
                "order": 0,
                "tag": "section",
                "id": "hero",
                "selector": "section#hero",
                "heading": "Build Faster",
                "bbox": {"x": 0, "y": 80, "width": 1440, "height": 520, "above_the_fold": True},
            },
            {
                "order": 1,
                "tag": "section",
                "id": "faq-wrap",
                "selector": "section#faq-wrap",
                "heading": "Frequently Asked Questions",
                "bbox": {"x": 0, "y": 1200, "width": 1440, "height": 600, "above_the_fold": False},
            },
        ],
        "visual_elements": [
            {
                "element_id": "el_cta_1",
                "tag_name": "button",
                "selector": "button#start-trial",
                "text_excerpt": "Start Free Trial",
                "bbox": {"x": 120, "y": 320, "width": 180, "height": 48, "above_the_fold": True},
            }
        ],
    }

    manifest = attach_visual_geometry(
        sections=sections,
        visual_bundle=visual_bundle,
        analysis_id="audit_sec_002",
        page_url="https://example.com/",
        visual_store=store,
    )
    assert manifest["capture_status"] == "completed"
    assert sections[0].match_method == "exact_selector"
    assert sections[0].match_confidence == "exact"
    assert sections[0].screenshot_url and sections[0].screenshot_path
    assert len(sections[0].visual_elements) == 1
    assert sections[0].visual_elements[0].element_id == "el_cta_1"

    assert sections[1].match_method == "heading_text"
    assert sections[1].match_confidence == "high"
    assert sections[1].screenshot_url is not None

    # Unmatched section stays unresolved instead of attaching a wrong crop
    assert sections[2].match_confidence == "unresolved"
    assert sections[2].screenshot_url is None


def test_visual_anchor_resolver_across_pillars_and_copywriting(tmp_path: Path):
    hero_path = str(tmp_path / "hero.webp")
    faq_path = str(tmp_path / "faq.webp")
    vp_path = str(tmp_path / "viewport.webp")
    for p in (hero_path, faq_path, vp_path):
        Path(p).write_bytes(_make_png_bytes(400, 200))

    page = PageEvidence(
        url="https://example.com/",
        page_hash=page_url_hash("https://example.com/"),
        capture_id="cap_1234567890ab",
        full_screenshot_url="/api/v1/analyses/a1/visuals/h/cap_1234567890ab/assets/full.webp",
        viewport_screenshot_url="/api/v1/analyses/a1/visuals/h/cap_1234567890ab/assets/viewport.webp",
        viewport_screenshot_path=vp_path,
        sections=[
            PageSection(
                section_id="sec_hero",
                section_role="hero",
                heading_text="Grow Revenue",
                selector="section#hero",
                screenshot_url="/api/v1/analyses/a1/visuals/h/cap_1234567890ab/assets/sections/sec_hero.webp",
                screenshot_path=hero_path,
            ),
            PageSection(
                section_id="sec_faq",
                section_role="faq",
                heading_text="FAQ",
                selector="section#faq",
                screenshot_url="/api/v1/analyses/a1/visuals/h/cap_1234567890ab/assets/sections/sec_faq.webp",
                screenshot_path=faq_path,
            ),
        ],
    )

    f_cro_exact = SimpleNamespace(
        finding_id="CRO-001",
        title="Weak hero CTA contrast",
        category="cro",
        affected_urls=["https://example.com/"],
        evidence=[FindingEvidence(url="https://example.com/", selector="section#hero")],
    )
    f_aeo_role = SimpleNamespace(
        finding_id="AEO-002",
        title="FAQ answers lack concise summary",
        category="aeo",
        affected_urls=["https://example.com/"],
        evidence=[FindingEvidence(url="https://example.com/")],
    )
    f_seo_page_fallback = SimpleNamespace(
        finding_id="SEO-003",
        title="Slow TTFB response time",
        category="technical_seo",
        affected_urls=["https://example.com/"],
        evidence=[FindingEvidence(url="https://example.com/")],
    )
    f_domain_wide = SimpleNamespace(
        finding_id="SEO-004",
        title="Missing robots.txt sitemap directive",
        category="technical_seo",
        scope_classification="domain_wide",
        affected_urls=[],
        evidence=[FindingEvidence()],
    )
    copy_sec = CopySection(section_id="sec_hero", section_name="Hero", suggested_copy="New headline")
    report = SimpleNamespace(
        findings=[f_cro_exact, f_aeo_role, f_seo_page_fallback, f_domain_wide],
        page_reports=[SimpleNamespace(url="https://example.com/", suggested_copy=SimpleNamespace(sections=[copy_sec]))],
    )

    stats = attach_visual_anchors(report, [page], "a1")
    assert stats["anchored"] == 3
    assert stats["unresolved"] == 1
    assert stats["copy_sections_anchored"] == 1

    assert f_cro_exact.evidence[0].visual_anchor_confidence == "exact"
    assert f_cro_exact.evidence[0].section_id == "sec_hero"

    assert f_aeo_role.evidence[0].visual_anchor_confidence == "medium"
    assert f_aeo_role.evidence[0].section_id == "sec_faq"

    assert f_seo_page_fallback.evidence[0].visual_anchor_confidence == "low"
    assert f_seo_page_fallback.evidence[0].section_role == "viewport"

    assert f_domain_wide.evidence[0].visual_anchor_confidence == "unresolved"
    assert f_domain_wide.evidence[0].visual_snapshot_url is None

    assert copy_sec.visual_snapshot_url == page.sections[0].screenshot_url
    assert copy_sec.visual_anchor_confidence == "exact"


def test_durable_execution_events_sequence_replay_and_sanitization(tmp_path: Path):
    store1 = ExecutionEventStore(base_dir=tmp_path)
    e1 = store1.record(
        analysis_id="run_evt_1",
        event_type="page_visual_captured",
        pillar="crawl",
        agent_name="Visual Crawler",
        page_url="https://example.com/",
        message="Captured homepage",
        payload={"viewport_url": "/api/v1/...", "raw_bytes": b"secret", "inline": "data:image/png;base64,AAAA"},
    )
    e2 = store1.record(
        analysis_id="run_evt_1",
        event_type="section_analyzing",
        pillar="cro",
        agent_name="CRO Agent",
        section_id="sec_hero",
        message="Inspecting hero CTA",
    )
    assert e1.sequence == 1
    assert e2.sequence == 2
    assert "raw_bytes" not in e1.payload
    assert "inline" not in e1.payload

    # Fresh store instance simulates worker restart — sequence continues monotonically
    store2 = ExecutionEventStore(base_dir=tmp_path)
    e3 = store2.record(
        analysis_id="run_evt_1",
        event_type="finding_verified",
        pillar="cro",
        finding_id="CRO-001",
        message="Verified hero CTA finding",
    )
    assert e3.sequence == 3

    replayed, last_seq, has_more = store2.list_events("run_evt_1", since_sequence=1, pillar="cro")
    assert last_seq == 3
    assert has_more is False
    assert [e.sequence for e in replayed] == [2, 3]


def test_visuals_and_events_api_auth_and_serving(tmp_path: Path, monkeypatch):
    analysis_id = "audit_api_99"
    vis_root = tmp_path / "runs" / analysis_id / "visuals"
    store = VisualSnapshotStore(analysis_id, storage_root=vis_root)
    manifest = store.save_page_capture(
        url="https://example.com/",
        full_image_bytes=_make_png_bytes(600, 900),
        viewport_width=600,
        viewport_height=450,
        document_width=600,
        document_height=900,
    )
    p_hash = manifest["page_hash"]
    cap_id = manifest["capture_id"]

    ev_store = ExecutionEventStore(base_dir=tmp_path / "runs")
    ev_store.record(analysis_id=analysis_id, event_type="audit_started", message="Started")

    monkeypatch.setattr(visuals_route, "VisualSnapshotStore", lambda aid: VisualSnapshotStore(aid, storage_root=tmp_path / "runs" / aid / "visuals"))
    monkeypatch.setattr(visuals_route, "execution_event_store", ev_store)

    allowed_user = UserIdentity(user_id="u1", org_id="org1", email="u1@example.com", role="admin")
    denied_user = UserIdentity(user_id="u2", org_id="org2", email="u2@example.com", role="member")

    def fake_require_analysis(aid: str, user: UserIdentity):
        if user.user_id != "u1":
            raise HTTPException(status_code=403, detail="Forbidden")
        return SimpleNamespace(analysis_id=aid)

    monkeypatch.setattr(visuals_route, "require_analysis", fake_require_analysis)

    app = FastAPI()
    app.include_router(visuals_route.router, prefix="/api/v1")
    app.dependency_overrides[get_current_user] = lambda: allowed_user
    client = TestClient(app)

    r_idx = client.get(f"/api/v1/analyses/{analysis_id}/visuals")
    assert r_idx.status_code == 200
    assert r_idx.json()["page_count"] == 1

    r_img = client.get(f"/api/v1/analyses/{analysis_id}/visuals/{p_hash}/{cap_id}/assets/viewport.webp")
    assert r_img.status_code == 200
    assert r_img.headers["content-type"] == "image/webp"
    assert "private" in r_img.headers["cache-control"]

    r_trav = client.get(f"/api/v1/analyses/{analysis_id}/visuals/{p_hash}/{cap_id}/assets/..%2Fmanifest.json")
    assert r_trav.status_code == 404

    r_ev = client.get(f"/api/v1/analyses/{analysis_id}/events")
    assert r_ev.status_code == 200
    assert r_ev.json()["count"] == 1

    # Unauthorized tenant is blocked with 403
    app.dependency_overrides[get_current_user] = lambda: denied_user
    assert client.get(f"/api/v1/analyses/{analysis_id}/visuals").status_code == 403
    assert client.get(f"/api/v1/analyses/{analysis_id}/events").status_code == 403


def test_five_point_card_visual_embedding_dedup_and_budget(tmp_path: Path):
    img_path = tmp_path / "sec_hero.webp"
    img = Image.new("RGB", (300, 120), color=(20, 120, 200))
    img.save(img_path, format="WEBP")

    f1 = {
        "finding_id": "CRO-01",
        "title": "Hero CTA clarity",
        "severity": "HIGH",
        "affected_urls": ["https://example.com/"],
        "evidence": [
            {
                "evidence_id": "EV_1",
                "url": "https://example.com/",
                "section_role": "hero",
                "capture_id": "cap_1234567890ab",
                "visual_snapshot_path": str(img_path),
                "visual_anchor_confidence": "exact",
            }
        ],
    }
    f2 = {
        "finding_id": "SEO-02",
        "title": "Hero H1 length",
        "severity": "MEDIUM",
        "affected_urls": ["https://example.com/"],
        "evidence": [
            {
                "evidence_id": "EV_2",
                "url": "https://example.com/",
                "section_role": "hero",
                "capture_id": "cap_1234567890ab",
                "visual_snapshot_path": str(img_path),
                "visual_anchor_confidence": "high",
            }
        ],
    }
    f_no_visual = {
        "finding_id": "SEO-03",
        "title": "Missing sitemap",
        "severity": "LOW",
        "evidence": [{"evidence_id": "EV_3"}],
    }

    budget = {"used": 0, "limit": 5, "seen_paths": set()}
    html1 = render_five_point_finding_card(f1, visual_budget=budget)
    html2 = render_five_point_finding_card(f2, visual_budget=budget)
    html3 = render_five_point_finding_card(f_no_visual, visual_budget=budget)

    assert "data:image/webp;base64," in html1
    assert "VISUAL SECTION EVIDENCE" in html1
    assert budget["used"] == 1
    # Second card referencing the same crop is deduplicated instead of duplicating image bytes
    assert "data:image/webp;base64," not in html2
    assert "preview rendered above" in html2
    # Finding without visual evidence never renders a fake placeholder
    assert "VISUAL SECTION EVIDENCE" not in html3
    assert "data:image/" not in html3


def test_crawler_priority_visual_page_budget():
    assert CrawlerService._is_priority_visual_page("https://example.com/", "https://example.com/", "general", 0, 10) is True
    assert CrawlerService._is_priority_visual_page("https://example.com/pricing", "https://example.com/", "general", 9, 10) is True
    assert CrawlerService._is_priority_visual_page("https://example.com/blog/post-99", "https://example.com/", "blog", 9, 10) is False
    assert CrawlerService._is_priority_visual_page("https://example.com/pricing", "https://example.com/", "pricing", 10, 10) is False
