"""The page-by-page audit comparison and the finished-PDF check, as the app uses them."""
import io
from types import SimpleNamespace

from pypdf import PdfReader, PdfWriter
from pypdf.constants import PageLabelStyle
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.api.routes.findings import compare_audit_reports
from app.domain.change_intelligence import page_changes
from app.domain.models import CrawlManifest, PageEvidence
from app.reports import pdf_generator
from app.reports.books.pdf_qa_gate import pdf_warnings


def _report(**page):
    base = {"url": "https://ex.com/a", "title": "Pricing", "h1": ["Pricing"], "meta_description": "Plans", "word_count": 500,
            "schema_types": ["Product"], "ttfb_ms": 200.0, "robots_meta": "index"}
    pages = [PageEvidence(**{**base, **page})]
    return SimpleNamespace(crawl_manifest=CrawlManifest(domain="ex.com", base_url="https://ex.com", pages=pages), findings=[])


def _by_field(before, after):
    return {c["field"]: c for c in page_changes(before, after)["changes"]}


def test_identical_pages_have_no_changes():
    assert page_changes(_report(), _report()) == {"total": 0, "pages_changed": 0, "changes": []}


def test_real_page_records_are_compared_field_by_field():
    out = _by_field(_report(canonical_url="https://ex.com/a"), _report(
        title="Plans", h1=[], meta_description="New", robots_meta="noindex", schema_types=[], word_count=100, ttfb_ms=900.0))
    assert set(out) == {"title", "h1", "meta_description", "robots", "canonical", "structured_data", "word_count", "ttfb_ms"}
    assert out["robots"]["severity"] == "HIGH"
    assert (out["title"]["previous"], out["title"]["current"]) == ("Pricing", "Plans")
    assert out["h1"]["current"] is None


def test_unmeasured_and_tiny_differences_are_not_reported():
    assert _by_field(_report(), _report(ttfb_ms=0.0, word_count=0)) == {}
    assert _by_field(_report(), _report(ttfb_ms=260.0, word_count=510)) == {}


def test_a_page_that_now_fails_reports_only_the_status():
    assert set(_by_field(_report(), _report(status_code=500, title="Server error", h1=[]))) == {"status_code"}


def test_a_field_one_audit_did_not_store_is_not_a_change():
    short = SimpleNamespace(page_reports=[SimpleNamespace(url="https://ex.com/a", title="Pricing", status_code=200, word_count=500)])
    assert page_changes(short, _report())["changes"] == []


def test_long_lists_are_cut_but_counted():
    def many(title):
        pages = [{"url": f"https://ex.com/{i}", "title": title} for i in range(30)]
        return {"crawl_manifest": {"pages": pages}}
    out = page_changes(many("a"), many("b"), limit=10)
    assert out["total"] == out["pages_changed"] == 30 and len(out["changes"]) == 10


def test_compare_endpoint_payload_carries_page_changes():
    out = compare_audit_reports(_report(), _report(title="Plans"))
    assert out["page_changes"]["changes"][0]["field"] == "title"


def _pdf(texts, cover=False):
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(width=595, height=842)
        if text:
            stream = DecodedStreamObject()
            lines = " T* ".join(f"({line}) Tj" for line in text.split("\n"))
            stream.set_data(f"BT /F1 10 Tf 14 TL 40 800 Td {lines} ET".encode("latin-1"))
            page[NameObject("/Contents")] = writer._add_object(stream)
            font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                     NameObject("/BaseFont"): NameObject("/Helvetica")})
            page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    if cover:
        writer.set_page_label(0, 0, prefix="Cover")
        writer.set_page_label(1, len(texts) - 1, style=PageLabelStyle.DECIMAL, start=1)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_good_book_with_a_cover_has_no_warnings():
    pdf = _pdf(["Audit book", "Contents\n1 / 2", "Your plan costs $49 per month\n3 / 10\n2 / 2"], cover=True)
    assert "2 / 2" in PdfReader(io.BytesIO(pdf)).pages[2].extract_text()
    assert pdf_warnings(pdf, SimpleNamespace(), "SEO") == []


def test_problems_in_the_pdf_become_warnings():
    out = pdf_warnings(_pdf(["Contents\n1 / 3", "", "Fixing this adds $20,000 in revenue\n9 / 3"]), SimpleNamespace(), "SEO")
    assert len(out) == 3
    assert any("Blank page" in w for w in out) and any("9 of 3" in w for w in out) and any("$20,000 in revenue" in w for w in out)


def test_revenue_figures_are_fine_when_analytics_were_measured():
    pdf = _pdf(["Organic sales were $20,000"])
    assert pdf_warnings(pdf, SimpleNamespace(google_performance={"analytics": {"state": "MEASURED"}}), "SEO") == []
    assert len(pdf_warnings(pdf, SimpleNamespace(google_performance={"analytics": {"state": "NOT_CONNECTED"}}), "SEO")) == 1


def test_a_broken_pdf_is_reported_and_does_not_raise():
    assert pdf_warnings(b"not a pdf", SimpleNamespace(), "SEO") == ["The finished PDF could not be checked."]


def test_warnings_are_kept_with_the_pdf_and_replaced_with_it(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_generator, "_RUNS_ROOT", tmp_path)
    report = SimpleNamespace(report_id="r1", generated_at="t", findings=[])
    version = pdf_generator._report_version(report)
    assert pdf_generator.book_pdf_warnings("a1", report, "COMPLETE") is None
    for key, warnings in ((f"master-{version}-w1", ["old"]), (f"master-{version}-w2", ["new"])):
        pdf_generator._write_cached_book_pdf("a1", key, b"%PDF", supersedes="master")
        pdf_generator._write_pdf_warnings("a1", key, warnings)
    assert pdf_generator.book_pdf_warnings("a1", report, "COMPLETE") == ["new"]
    assert len(list((tmp_path / "a1" / "books").glob("*.checks.json"))) == 1
    assert pdf_generator.book_pdf_warnings("a1", SimpleNamespace(report_id="r2"), "COMPLETE") is None
