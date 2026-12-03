"""Disk cache for user PDF downloads, including complete-book fallback."""
from app.reports import pdf_generator as pdf_mod


def test_pdf_cache_roundtrip(tmp_path):
    path = tmp_path / "complete_audit_book.pdf"
    payload = b"%PDF-1.4 " + (b"x" * 200)
    pdf_mod._write_cached_pdf(path, payload)
    assert pdf_mod._read_cached_pdf(path) == payload
    assert pdf_mod._read_cached_pdf(tmp_path / "missing.pdf") is None


def test_resolve_cached_pdf_falls_back_to_complete_book(monkeypatch, tmp_path):
    def fake_path(analysis_id: str, family: str):
        safe = (family or "complete").lower()
        return tmp_path / analysis_id / f"{safe}_audit_book.pdf"

    monkeypatch.setattr(pdf_mod, "_pdf_cache_path", fake_path)
    complete = fake_path("run_done", "complete")
    pdf_mod._write_cached_pdf(complete, b"%PDF-1.4 complete" + (b"y" * 200))

    seo_hit = pdf_mod._resolve_cached_pdf("run_done", "seo")
    assert seo_hit is not None
    assert seo_hit.startswith(b"%PDF-1.4 complete")
    assert pdf_mod._resolve_cached_pdf("run_done", "complete") == seo_hit
    assert pdf_mod._resolve_cached_pdf("run_other", "seo") is None

    seo_path = fake_path("run_done", "seo")
    pdf_mod._write_cached_pdf(seo_path, b"%PDF-1.4 seo-only" + (b"z" * 200))
    seo_specific = pdf_mod._resolve_cached_pdf("run_done", "seo")
    assert seo_specific.startswith(b"%PDF-1.4 seo-only")


def test_pdf_cache_path_sanitizes_family():
    path = pdf_mod._pdf_cache_path("run_abc", "COMPLETE")
    assert path.as_posix().endswith("run_abc/exports/complete_audit_book.pdf")
    seo = pdf_mod._pdf_cache_path("run_abc", "SEO Book!")
    assert seo.name == "seo_book_audit_book.pdf"
