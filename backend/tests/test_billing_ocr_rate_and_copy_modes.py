"""GST at checkout, PDF OCR fallback, adaptive light-check rate, and Sonnet section-fix mode."""
from __future__ import annotations

import io

import pytest

from app.core.config import settings


# ---------------------------------------------------------------------------
# GST
# ---------------------------------------------------------------------------


def test_gst_is_zero_without_seller_gstin(monkeypatch):
    from app.payments import gst_billing as g

    monkeypatch.setattr(settings, "SELLER_GSTIN", "")
    assert g.gst_enabled() is False
    assert g.gst_amount_inr(2500) == 0
    assert g.total_with_gst_inr(2500) == 2500


def test_gst_18_percent_and_split_with_seller_gstin(monkeypatch):
    from app.payments import gst_billing as g

    monkeypatch.setattr(settings, "SELLER_GSTIN", "29ABCDE1234F1Z5")  # Karnataka
    monkeypatch.setattr(settings, "SELLER_STATE_CODE", "")
    assert g.gst_enabled() is True
    assert g.gst_amount_inr(2500) == 450
    assert g.total_with_gst_inr(2500) == 2950
    same_state = g.gst_split(2500, 450, buyer_gstin="29XYZAB1234C1Z9")
    assert same_state == {"is_inter_state": False, "cgst": 225, "sgst": 225, "igst": 0}
    other_state = g.gst_split(2500, 450, state_code="27")  # Maharashtra
    assert other_state == {"is_inter_state": True, "cgst": 0, "sgst": 0, "igst": 450}
    unknown = g.gst_split(2500, 450)
    assert unknown["igst"] == 450


def test_invalid_seller_gstin_does_not_enable_gst(monkeypatch):
    from app.payments import gst_billing as g

    monkeypatch.setattr(settings, "SELLER_GSTIN", "not-a-gstin")
    assert g.gst_enabled() is False and g.gst_amount_inr(1000) == 0


# ---------------------------------------------------------------------------
# OCR fallback for scanned PDFs
# ---------------------------------------------------------------------------


def _blank_pdf(pages: int = 2) -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_ocr_reports_unavailable_without_tesseract(monkeypatch):
    import pytesseract

    from app.crawl.pdf_audit import ocr_pdf_pages

    def missing():
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "get_tesseract_version", missing)
    assert ocr_pdf_pages(_blank_pdf())["ocr_status"] == "OCR_UNAVAILABLE"


@pytest.mark.asyncio
async def test_scanned_pdf_text_comes_from_ocr(monkeypatch):
    import app.crawl.pdf_audit as pdf_mod
    from app.domain.commercial.enterprise_packs import PAGE_CAP_POLICY

    data = _blank_pdf(3)

    async def fake_request(client, method, url, *, max_bytes, timeout):
        if method == "HEAD":
            return 200, {"content-type": "application/pdf", "content-length": str(len(data))}, b"", False
        return 200, {}, data, False

    monkeypatch.setattr(pdf_mod, "_safe_request", fake_request)
    monkeypatch.setattr(
        pdf_mod,
        "ocr_pdf_pages",
        lambda body, **k: {"ocr_status": "OK", "ocr_pages": 3, "ocr_words": 4, "text": "Model X spec sheet"},
    )

    class Store:
        def __init__(self):
            self.items = []

        def add_evidence(self, **kw):
            self.items.append(kw)
            return type("E", (), {"id": "ev_1"})()

    store = Store()
    res = await pdf_mod.audit_pdfs(
        {"https://s.in/spec.pdf": ["https://s.in/p"]}, deep_limit=1, policy=PAGE_CAP_POLICY, evidence_store=store
    )
    assert res["scanned_no_text"] == ["https://s.in/spec.pdf"]
    assert res["ocr_read"] == ["https://s.in/spec.pdf"]
    assert store.items and "Model X spec sheet" in store.items[0]["text"]


# ---------------------------------------------------------------------------
# Adaptive rate
# ---------------------------------------------------------------------------


def test_adaptive_rate_speeds_up_and_backs_off():
    from app.crawl.rate_limit import AdaptiveRateLimiter

    lim = AdaptiveRateLimiter(start_rps=6, max_rps=15, step_after=5)
    for _ in range(100):
        lim.report(200, 0.1)
    assert lim.rps == 15
    lim.report(429)
    assert lim.rps == 7.5 and lim.backoffs == 1
    lim.report(None)  # timeout
    assert lim.rps == 3.75
    for _ in range(100):
        lim.report(200, 5.0)  # slow answers never speed it up
    assert lim.rps == 3.75


# ---------------------------------------------------------------------------
# Sonnet: full rewrites vs section fixes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_page_intelligence_splits_full_rewrites_and_section_fixes(monkeypatch):
    from app.crawl.page_intelligence import PageIntelligenceAgent
    from app.domain.models import PageEvidence

    pages = [PageEvidence(url=f"https://s.in/{'' if i == 0 else f'p{i}'}", page_type="general", word_count=300) for i in range(8)]
    calls = []

    async def fake_analyze(self, page, profile, blackboard=None, enable_llm_copy=True, model_tier="", adapt_from=None, copy_mode="full", token_cap=None):
        calls.append((page.url, model_tier, copy_mode))
        from app.domain.models import PageReport

        return PageReport(url=page.url, page_type=page.page_type)

    monkeypatch.setattr(PageIntelligenceAgent, "_analyze_page", fake_analyze)

    class BB:
        pages_ = pages
        business_profile = None
        blackboard_state = {"budget_plan": {"depth_mode": "tiered_frontier", "frontier_copy_page_cap": 5, "frontier_full_rewrite_cap": 2}}
        page_reports = []

    bb = BB()
    bb.pages = pages
    agent = PageIntelligenceAgent.__new__(PageIntelligenceAgent)
    agent.model_router = None
    try:
        await PageIntelligenceAgent.run(agent, bb)
    except Exception:
        pass  # only the routing decisions matter here
    modes = {(tier, mode) for _, tier, mode in calls}
    full = [c for c in calls if c[1] == "reasoning_model" and c[2] == "full"]
    sections = [c for c in calls if c[1] == "reasoning_model" and c[2] == "sections"]
    fast = [c for c in calls if c[1] == "fast_slm"]
    assert len(full) == 2 and len(sections) == 3 and len(fast) == 3, modes
    assert any(u == "https://s.in/" for u, _, _ in full)  # homepage gets the full rewrite
