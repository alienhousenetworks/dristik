from pathlib import Path
from types import SimpleNamespace

from app.api.routes.audits.enterprise_contract import _extract_crawl_urls, _build_connector_coverage
from app.reports.pdf_generator import BOOK_TEMPLATE_VERSION, _book_cache_path, _read_cached_book_pdf, _write_cached_book_pdf


def test_book_pdf_disk_cache_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr("app.reports.pdf_generator._RUNS_ROOT", tmp_path)
    aid = "run_test_cache_01"
    assert _read_cached_book_pdf(aid, "master") is None

    payload = b"%PDF-1.4\n%test-master-book\n"
    _write_cached_book_pdf(aid, "master", payload)

    cached_path = _book_cache_path(aid, "master")
    assert cached_path == tmp_path / aid / "books" / f"master.{BOOK_TEMPLATE_VERSION}.pdf"
    assert cached_path.is_file()
    assert _read_cached_book_pdf(aid, "master") == payload


def test_extract_crawl_urls_preserves_exact_failed_reasons():
    page_ok = SimpleNamespace(url="https://example.com/", status_code=200, error=None, html="<html></html>", title="Home")
    page_403 = SimpleNamespace(url="https://example.com/private", status_code=403, error=None)
    page_err = SimpleNamespace(url="https://example.com/timeout", status_code=504, error="ReadTimeout after 15s")
    manifest = SimpleNamespace(
        discovered_urls=["https://example.com/", "https://example.com/private", "https://example.com/timeout"],
        pages=[page_ok, page_403, page_err],
        failed_urls={"https://example.com/robots": "Blocked by robots.txt"},
    )
    run = SimpleNamespace(
        analysis_id="run_diag_1",
        website_url="https://example.com/",
        status="completed",
        report=SimpleNamespace(crawl_manifest=manifest, external_authority=None, honest_scores=None),
    )

    scope = _extract_crawl_urls(run)
    assert scope["failed_urls_detail"]["https://example.com/private"] == "HTTP 403"
    assert scope["failed_urls_detail"]["https://example.com/timeout"] == "ReadTimeout after 15s"
    assert scope["failed_urls_detail"]["https://example.com/robots"] == "Blocked by robots.txt"

    sources = _build_connector_coverage(run, scope)
    crawl_source = next(s for s in sources if s["source"] == "Website crawl")
    assert crawl_source["failed_urls_detail"]["https://example.com/robots"] == "Blocked by robots.txt"
