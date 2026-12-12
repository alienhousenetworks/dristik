"""Disk cache for rendered report books (one versioned file per audit and book)."""
from app.reports import pdf_generator as pdf_mod


def test_book_cache_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_mod, "_RUNS_ROOT", tmp_path)
    payload = b"%PDF-1.4 " + (b"x" * 200)
    pdf_mod._write_cached_book_pdf("run_done", "seo", payload)
    assert pdf_mod._read_cached_book_pdf("run_done", "seo") == payload
    assert pdf_mod._read_cached_book_pdf("run_done", "geo") is None
    assert pdf_mod._read_cached_book_pdf("run_other", "seo") is None


def test_empty_render_is_never_cached(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_mod, "_RUNS_ROOT", tmp_path)
    pdf_mod._write_cached_book_pdf("run_empty", "seo", b"")
    assert pdf_mod._read_cached_book_pdf("run_empty", "seo") is None
    assert not pdf_mod._book_cache_path("run_empty", "seo").exists()


def test_book_cache_path_is_sanitized_and_versioned(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_mod, "_RUNS_ROOT", tmp_path)
    path = pdf_mod._book_cache_path("run_abc/../x", "SEO Book!")
    assert path.parent == tmp_path / "run_abcx" / "books"
    assert path.name == f"seobook.{pdf_mod.BOOK_TEMPLATE_VERSION}.pdf"
    assert pdf_mod._book_cache_path("", "").name == f"book.{pdf_mod.BOOK_TEMPLATE_VERSION}.pdf"
