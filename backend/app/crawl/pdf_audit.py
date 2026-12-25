"""PDF inventory and deep audit for Enterprise page packs.

- **Inventory (all linked PDFs, free):** URL, which pages link to it, HEAD status, size,
  content type. No download.
- **Deep audit (top N by internal links, from the pack allowance):** download up to the
  byte cap, read the text layer of up to `max_pdf_pages_analyzed` pages with pypdf, and
  record: page count, text layer present (scanned PDFs are invisible to search and AI),
  title metadata, size, and whether the linking product page is thin (specs locked in a
  PDF). Large catalogs are sampled: first pages + evenly spaced sections. No OCR.

Credits: 20 PDF pages = 1 credit (reported, separate from deep page credits).
"""
from __future__ import annotations

import asyncio
import io
import logging
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlparse

import httpx

from app.core.security.ssrf import is_safe_url

logger = logging.getLogger(__name__)

LARGE_PDF_BYTES = 10 * 1024 * 1024
MAX_INVENTORY_PDFS = 500


def is_pdf_url(url: str) -> bool:
    return (urlparse(url).path or "").lower().endswith(".pdf")


def collect_pdf_links(pages: Sequence[Any], extra_urls: Iterable[str] = ()) -> Dict[str, List[str]]:
    """PDF URL -> pages that link to it (internal and external links, plus sitemap URLs)."""
    linked: Dict[str, List[str]] = defaultdict(list)
    for p in pages:
        src = getattr(p, "url", "") or ""
        for link in list(getattr(p, "internal_links", None) or []) + list(getattr(p, "external_links", None) or []):
            if isinstance(link, str) and is_pdf_url(link):
                absolute = urljoin(src, link).split("#")[0]
                if src not in linked[absolute]:
                    linked[absolute].append(src)
    for u in extra_urls:
        if isinstance(u, str) and is_pdf_url(u):
            linked.setdefault(u.split("#")[0], [])
    return dict(linked)


async def _safe_request(
    client: httpx.AsyncClient, method: str, url: str, *, max_bytes: int, timeout: float
) -> Tuple[int, Dict[str, str], bytes, bool]:
    """HEAD/GET with manual, SSRF-checked redirects and a byte cap. Returns (status, headers, body, truncated)."""
    current = url
    for _ in range(6):
        ok, reason = await asyncio.to_thread(is_safe_url, current)
        if not ok:
            raise ValueError(f"SSRF blocked: {reason}")
        async with client.stream(method, current, follow_redirects=False, timeout=timeout) as resp:
            if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                current = urljoin(current, resp.headers["location"])
                continue
            headers = {k.lower(): v for k, v in resp.headers.items()}
            body = bytearray()
            truncated = False
            if method == "GET":
                async for chunk in resp.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > max_bytes:
                        truncated = True
                        break
            return resp.status_code, headers, bytes(body[:max_bytes]), truncated
    raise ValueError("TooManyRedirects")


def _sample_page_indexes(total: int, max_pages: int, sample_sections: int) -> List[int]:
    if total <= max_pages:
        return list(range(total))
    head = list(range(min(max_pages // 2, total)))
    remaining = max_pages - len(head)
    per_section = max(1, remaining // max(1, sample_sections))
    picked = list(head)
    for i in range(sample_sections):
        start = int(total * (i + 1) / (sample_sections + 1))
        picked.extend(range(start, min(total, start + per_section)))
    return sorted(set(picked))[:max_pages]


def extract_pdf_text(data: bytes, *, max_pages: int, sample_sections: int = 3) -> Dict[str, Any]:
    """Read the text layer of a PDF (pypdf). Never raises."""
    try:
        from pypdf import PdfReader
    except Exception:  # pragma: no cover - dependency listed in requirements
        return {"error": "pypdf_unavailable"}
    try:
        reader = PdfReader(io.BytesIO(data))
        total = len(reader.pages)
        idxs = _sample_page_indexes(total, max_pages, sample_sections)
        texts: List[str] = []
        pages_with_text = 0
        for i in idxs:
            try:
                t = reader.pages[i].extract_text() or ""
            except Exception:
                t = ""
            if len(t.strip()) >= 30:
                pages_with_text += 1
            texts.append(t)
        meta = reader.metadata or {}
        title = ""
        try:
            title = str(getattr(meta, "title", None) or meta.get("/Title") or "").strip()
        except Exception:
            title = ""
        full_text = "\n".join(texts)
        return {
            "page_count": total,
            "pages_analyzed": len(idxs),
            "sampled": total > len(idxs),
            "pages_with_text": pages_with_text,
            "has_text_layer": pages_with_text >= max(1, len(idxs) // 3),
            "title_metadata": title[:200],
            "word_count": len(full_text.split()),
            "text": full_text,
        }
    except Exception as exc:
        return {"error": type(exc).__name__}


def ocr_pdf_pages(data: bytes, *, max_pages: int = 20, languages: str = "eng+hin") -> Dict[str, Any]:
    """OCR the page images of a scanned PDF with Tesseract. Never raises.

    Scanned PDFs store each page as an embedded image, so the images are read directly from
    the PDF (no rasteriser needed). Returns status OCR_UNAVAILABLE when Tesseract is missing.
    """
    try:
        import pytesseract
        from PIL import Image
        from pypdf import PdfReader
    except Exception:
        return {"ocr_status": "OCR_UNAVAILABLE", "ocr_reason": "pytesseract/Pillow not installed"}
    try:
        pytesseract.get_tesseract_version()
    except Exception:
        return {"ocr_status": "OCR_UNAVAILABLE", "ocr_reason": "tesseract binary not installed"}
    try:
        reader = PdfReader(io.BytesIO(data))
        texts: List[str] = []
        pages_read = 0
        for page in reader.pages[: max(1, max_pages)]:
            page_text: List[str] = []
            try:
                images = list(page.images)
            except Exception:
                images = []
            # The largest image on a scanned page is the page itself.
            images = sorted(images, key=lambda im: len(getattr(im, "data", b"") or b""), reverse=True)[:1]
            for im in images:
                try:
                    pil = Image.open(io.BytesIO(im.data))
                    pil.thumbnail((2500, 2500))
                    page_text.append(pytesseract.image_to_string(pil, lang=languages) or "")
                except Exception:
                    try:
                        page_text.append(pytesseract.image_to_string(pil) or "")  # language pack missing
                    except Exception:
                        continue
            if page_text:
                pages_read += 1
                texts.append("\n".join(page_text))
        text = "\n".join(texts)
        return {
            "ocr_status": "OK" if text.strip() else "NO_TEXT_FOUND",
            "ocr_pages": pages_read,
            "ocr_words": len(text.split()),
            "text": text,
        }
    except Exception as exc:
        return {"ocr_status": "FAILED", "ocr_reason": type(exc).__name__}


async def audit_pdfs(
    pdf_links: Dict[str, List[str]],
    *,
    deep_limit: int,
    policy: Any,
    pages_by_url: Optional[Dict[str, Any]] = None,
    evidence_store: Any = None,
    user_agent: str = "DristikPdfAuditBot/1.0",
    timeout: float = 20.0,
    concurrency: int = 3,
    ocr_enabled: bool = True,
    ocr_max_pages: int = 20,
    ocr_languages: str = "eng+hin",
) -> Dict[str, Any]:
    """Inventory every linked PDF (HEAD) and deep-audit the top `deep_limit` by inlinks."""
    if not pdf_links:
        return {"pdfs_found": 0, "inventory": [], "deep": [], "credits_used": 0}
    ranked = sorted(pdf_links.items(), key=lambda kv: len(kv[1]), reverse=True)
    inventory_targets = ranked[:MAX_INVENTORY_PDFS]
    sem = asyncio.Semaphore(max(1, concurrency))
    max_bytes = int(getattr(policy, "max_pdf_download_bytes", 25 * 1024 * 1024))
    max_pages = int(getattr(policy, "max_pdf_pages_analyzed", 100))
    sections = int(getattr(policy, "catalog_pdf_sample_sections", 3))
    pages_by_url = pages_by_url or {}

    async with httpx.AsyncClient(headers={"User-Agent": user_agent}) as client:

        async def head_one(url: str, linked_from: List[str]) -> Dict[str, Any]:
            row: Dict[str, Any] = {"url": url, "linked_from": linked_from[:10], "inlinks": len(linked_from)}
            async with sem:
                try:
                    status, headers, _, _ = await _safe_request(client, "HEAD", url, max_bytes=0, timeout=timeout)
                    row["status_code"] = status
                    row["content_type"] = headers.get("content-type", "")
                    size = headers.get("content-length")
                    row["size_bytes"] = int(size) if size and size.isdigit() else None
                    row["x_robots_tag"] = headers.get("x-robots-tag", "")
                except Exception as exc:
                    row["error"] = type(exc).__name__
            return row

        inventory = list(await asyncio.gather(*[head_one(u, lf) for u, lf in inventory_targets]))

        deep_candidates = [
            r for r in inventory
            if not r.get("error") and 200 <= int(r.get("status_code") or 0) < 300
        ][: max(0, int(deep_limit))]

        async def deep_one(row: Dict[str, Any]) -> Dict[str, Any]:
            url = row["url"]
            out: Dict[str, Any] = {"url": url, "linked_from": row.get("linked_from", []), "inlinks": row.get("inlinks", 0)}
            size = row.get("size_bytes")
            out["size_bytes"] = size
            if size and size > max_bytes:
                out["skipped"] = "TOO_LARGE"
                return out
            async with sem:
                try:
                    status, _headers, body, truncated = await _safe_request(
                        client, "GET", url, max_bytes=max_bytes, timeout=timeout * 2
                    )
                except Exception as exc:
                    out["error"] = type(exc).__name__
                    return out
            if truncated:
                out["skipped"] = "TOO_LARGE"
                return out
            out["size_bytes"] = len(body)
            info = await asyncio.to_thread(extract_pdf_text, body, max_pages=max_pages, sample_sections=sections)
            text = info.pop("text", "") if isinstance(info, dict) else ""
            out.update(info)
            if info.get("has_text_layer") is False and ocr_enabled:
                # Scanned PDF: read it with OCR so its content still reaches the audit.
                ocr = await asyncio.to_thread(ocr_pdf_pages, body, max_pages=ocr_max_pages, languages=ocr_languages)
                ocr_text = ocr.pop("text", "") or ""
                out.update(ocr)
                if ocr_text.strip():
                    text = ocr_text
            out["credits"] = policy.credits_for_pdf_pages(int(info.get("pages_analyzed") or 1)) if not info.get("error") else 0
            thin_sources = [
                src for src in out["linked_from"]
                if src in pages_by_url and int(getattr(pages_by_url[src], "word_count", 0) or 0) < 250
            ]
            out["linked_from_thin_pages"] = thin_sources[:5]
            if evidence_store is not None and text:
                try:
                    out["evidence_id"] = getattr(
                        evidence_store.add_evidence(
                            source_type="pdf_document",
                            analyzer="pdf_audit",
                            url=url,
                            text=text[:4000],
                            value={
                                "page_count": out.get("page_count"),
                                "pages_analyzed": out.get("pages_analyzed"),
                                "has_text_layer": out.get("has_text_layer"),
                                "title_metadata": out.get("title_metadata"),
                                "word_count": out.get("word_count"),
                                "ocr_status": out.get("ocr_status"),
                            },
                        ),
                        "id",
                        None,
                    )
                except Exception:
                    logger.debug("PDF evidence record failed for %s", url, exc_info=True)
            return out

        deep = list(await asyncio.gather(*[deep_one(r) for r in deep_candidates]))

    return {
        "pdfs_found": len(pdf_links),
        "pdfs_inventoried": len(inventory),
        "inventory_truncated": len(pdf_links) > len(inventory),
        "inventory": inventory,
        "deep_limit": deep_limit,
        "deep": deep,
        "credits_used": sum(int(d.get("credits") or 0) for d in deep),
        "large_pdfs": [r["url"] for r in inventory if (r.get("size_bytes") or 0) > LARGE_PDF_BYTES][:20],
        "scanned_no_text": [d["url"] for d in deep if d.get("has_text_layer") is False][:20],
        "ocr_read": [d["url"] for d in deep if d.get("ocr_status") == "OK"][:20],
        "ocr_unavailable": any(d.get("ocr_status") == "OCR_UNAVAILABLE" for d in deep),
        "missing_title_metadata": [d["url"] for d in deep if not d.get("error") and not d.get("skipped") and not d.get("title_metadata")][:20],
        "specs_locked_in_pdf": [d["url"] for d in deep if d.get("linked_from_thin_pages")][:20],
        "too_large_skipped": [d["url"] for d in deep if d.get("skipped") == "TOO_LARGE"][:20],
        "broken": [r["url"] for r in inventory if r.get("error") or int(r.get("status_code") or 0) >= 400][:20],
    }
