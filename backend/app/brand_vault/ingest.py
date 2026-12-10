"""Knowledge document ingestion.

file -> text extraction -> metadata -> sections -> chunks (with character offsets) -> SHA-256 per
document and chunk -> embeddings (when an embedding model is available) -> source references ->
claim extraction. Extracted claims are always *proposed*: a document never creates an approved fact.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import re
import zipfile
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from app.brand_vault import facts, store

KINDS = ("pdf", "docx", "txt", "markdown", "html", "url", "sitemap", "catalog", "internal", "api_docs", "notion")
MAX_BYTES = 15 * 1024 * 1024
MAX_SITEMAP_PAGES = 25
CHUNK = 1200
OVERLAP = 150
MAX_CLAIMS_PER_DOC = 100
FetchFn = Callable[[str], Awaitable[Tuple[Optional[int], str, str]]]


class IngestError(ValueError):
    pass


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# ------------------------------------------------------------------------------ extractors -> (sections, metadata)
Section = Tuple[str, str, Optional[int]]  # heading, text, page


def _pdf(data: bytes) -> Tuple[List[Section], Dict[str, Any]]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise IngestError(f"Not a readable PDF: {type(exc).__name__}.")
    if reader.is_encrypted:
        raise IngestError("The PDF is encrypted.")
    secs = [(f"Page {i + 1}", (p.extract_text() or "").strip(), i + 1) for i, p in enumerate(reader.pages)]
    meta = reader.metadata or {}
    md = {"pages": len(reader.pages), "title": str(meta.get("/Title") or ""), "author": str(meta.get("/Author") or ""),
          "created": str(meta.get("/CreationDate") or "")}
    if not any(t for _, t, _ in secs):
        raise IngestError("No text found in the PDF (it may be scanned images; OCR is not applied).")
    return [s for s in secs if s[1]], md


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx(data: bytes) -> Tuple[List[Section], Dict[str, Any]]:
    from lxml import etree

    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        root = etree.fromstring(z.read("word/document.xml"))
    except Exception as exc:  # noqa: BLE001
        raise IngestError(f"Not a readable DOCX: {type(exc).__name__}.")
    md: Dict[str, Any] = {}
    if "docProps/core.xml" in z.namelist():
        core = etree.fromstring(z.read("docProps/core.xml"))
        for el in core:
            tag = el.tag.split("}")[-1]
            if tag in ("title", "creator", "created", "modified") and el.text:
                md[{"creator": "author"}.get(tag, tag)] = el.text
    secs: List[Section] = []
    heading, buf = "Document", []
    for p in root.iter(_W + "p"):
        style = p.find(f"{_W}pPr/{_W}pStyle")
        text = "".join(t.text or "" for t in p.iter(_W + "t")).strip()
        if not text:
            continue
        if style is not None and re.match(r"(?i)heading|title", style.get(_W + "val") or ""):
            if buf:
                secs.append((heading, "\n".join(buf), None))
            heading, buf = text[:200], []
        else:
            buf.append(text)
    if buf:
        secs.append((heading, "\n".join(buf), None))
    if not secs:
        raise IngestError("No text found in the DOCX.")
    return secs, md


def _markdown(text: str) -> Tuple[List[Section], Dict[str, Any]]:
    secs: List[Section] = []
    heading, buf = "Document", []
    title = ""
    for line in text.splitlines():
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            if "".join(buf).strip():
                secs.append((heading, "\n".join(buf).strip(), None))
            heading, buf = m.group(2).strip()[:200], []
            title = title or heading
        else:
            buf.append(line)
    if "".join(buf).strip():
        secs.append((heading, "\n".join(buf).strip(), None))
    return secs, {"title": title}


def _html(html: str, url: str = "") -> Tuple[List[Section], Dict[str, Any]]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "noscript", "svg", "nav", "footer", "form", "iframe"]):
        t.decompose()
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    desc = soup.find("meta", attrs={"name": "description"})
    md = {"title": title, "description": (desc.get("content") or "").strip() if desc else "",
          "language": (soup.html.get("lang") if soup.html else "") or "", "url": url}
    body = soup.body or soup
    secs: List[Section] = []
    heading, buf = title or "Page", []
    for el in body.find_all(["h1", "h2", "h3", "p", "li", "td", "dd", "blockquote"]):
        text = " ".join(el.get_text(" ").split())
        if not text:
            continue
        if el.name in ("h1", "h2", "h3"):
            if buf:
                secs.append((heading, "\n".join(buf), None))
            heading, buf = text[:200], []
        elif not el.find_parent(["li", "td"]) or el.name in ("li", "td"):
            buf.append(text)
    if buf:
        secs.append((heading, "\n".join(buf), None))
    if not secs:
        raise IngestError("No readable text on the page.")
    return secs, md


def _catalog(data: bytes, filename: str) -> Tuple[List[Section], Dict[str, Any]]:
    text = data.decode("utf-8-sig", errors="replace")
    rows: List[Dict[str, Any]] = []
    if filename.lower().endswith(".json") or text.lstrip().startswith(("[", "{")):
        obj = json.loads(text)
        rows = obj if isinstance(obj, list) else obj.get("products") or obj.get("items") or [obj]
    else:
        rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise IngestError("The catalogue has no rows.")
    secs: List[Section] = []
    for r in rows[:2000]:
        if not isinstance(r, dict):
            continue
        name = str(r.get("name") or r.get("title") or r.get("product") or r.get("sku") or "Product")
        body = "\n".join(f"{k}: {v}" for k, v in r.items() if v not in (None, "") and k)
        secs.append((f"Product: {name}"[:200], f"{name}. " + body, None))
    return secs, {"rows": len(rows), "columns": sorted({k for r in rows[:50] if isinstance(r, dict) for k in r})[:50]}


def _api_docs(data: bytes, filename: str) -> Tuple[List[Section], Dict[str, Any]]:
    text = data.decode("utf-8", errors="replace")
    try:
        spec = json.loads(text)
    except ValueError:
        spec = None
    if isinstance(spec, dict) and "paths" in spec:
        info = spec.get("info") or {}
        secs: List[Section] = [("Overview", f"{info.get('title', '')} {info.get('version', '')}. {info.get('description', '')}", None)]
        for path, ops in (spec.get("paths") or {}).items():
            for method, op in (ops or {}).items():
                if isinstance(op, dict):
                    secs.append((f"{method.upper()} {path}"[:200],
                                 f"{method.upper()} {path}: {op.get('summary', '')} {op.get('description', '')}".strip(), None))
        return secs, {"title": info.get("title", ""), "version": info.get("version", ""), "format": "openapi"}
    if filename.lower().endswith((".html", ".htm")):
        return _html(text)
    return _markdown(text)


def extract(kind: str, data: bytes, filename: str) -> Tuple[List[Section], Dict[str, Any]]:
    name = filename.lower()
    if kind == "pdf" or (kind == "internal" and name.endswith(".pdf")):
        return _pdf(data)
    if kind == "docx" or (kind == "internal" and name.endswith(".docx")):
        return _docx(data)
    if kind == "catalog":
        return _catalog(data, filename)
    if kind == "api_docs":
        return _api_docs(data, filename)
    text = data.decode("utf-8", errors="replace")
    if kind == "html" or name.endswith((".html", ".htm")):
        return _html(text)
    if kind in ("markdown", "internal") or name.endswith((".md", ".markdown")):
        secs, md = _markdown(text)
        if secs:
            return secs, md
    if not text.strip():
        raise IngestError("The file is empty.")
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    return [("Document", "\n\n".join(paras), None)], {}


# ------------------------------------------------------------------------------ chunking & embeddings
def chunk(sections: List[Section]) -> Tuple[str, List[Dict[str, Any]]]:
    """Chunks with offsets into the document text (sections joined by blank lines)."""
    full, out = "", []
    for heading, text, page in sections:
        base = len(full) + (2 if full else 0)
        full = (full + "\n\n" if full else "") + text
        pos = 0
        while pos < len(text):
            end = min(len(text), pos + CHUNK)
            if end < len(text):
                cut = max(text.rfind(". ", pos + CHUNK // 2, end), text.rfind("\n", pos + CHUNK // 2, end))
                end = cut + 1 if cut > 0 else end
            piece = text[pos:end].strip()
            if piece:
                start = base + pos + (len(text[pos:end]) - len(text[pos:end].lstrip()))
                out.append({"section": heading, "text": piece, "sha256": sha256(piece.encode()), "start": start,
                            "end": start + len(piece), "page": page})
            if end >= len(text):
                break
            pos = max(end - OVERLAP, pos + 1)
    return full, out


def embed(chunks: List[Dict[str, Any]]) -> str:
    """Adds packed vectors to chunks when an embedding model is available. Returns the model or a reason."""
    if os.getenv("BRAND_VAULT_EMBEDDINGS", "1") == "0" or not chunks:
        return "disabled"
    try:
        from app.crawl.embeddings import EmbeddingService
        from app.crawl.vector_store import _pack_vector

        svc = EmbeddingService()
        if not svc.is_available():
            return "unavailable"
        vecs = svc.embed_documents([c["text"] for c in chunks])
        from app.core.config import settings

        model = settings.EMBEDDING_MODEL or "intfloat/e5-small-v2"
        for c, v in zip(chunks, vecs):
            c["embedding"], c["embedding_model"] = _pack_vector(v), model
        return model
    except Exception as exc:  # noqa: BLE001 - retrieval falls back to lexical matching
        return f"failed: {type(exc).__name__}"


# ------------------------------------------------------------------------------ claim extraction
_SENT = re.compile(r"(?<=[.!?])\s+|\n+")


def propose_claims(org_id: str, project_id: str, doc_id: str, chunk_rows: List[Dict[str, Any]], actor: str,
                   places: List[str]) -> int:
    existing = {re.sub(r"\W+", " ", c["statement"].lower()).strip() for c in store.query_claims(org_id, project_id)}
    n = 0
    for ch in chunk_rows:
        for sent in _SENT.split(ch["text"]):
            sent = sent.strip()
            if not 25 <= len(sent) <= 400 or sent.endswith("?"):
                continue
            vals = facts.values(sent, places=places)
            cat = facts.category_of(sent)
            if not vals or not cat:
                continue
            key = re.sub(r"\W+", " ", sent.lower()).strip()
            if key in existing:
                continue
            existing.add(key)
            claim = store.insert_claim(org_id, project_id, {
                "category": cat, "subject": f"{facts.CATEGORIES[cat]}: {ch['section']}"[:200], "statement": sent,
                "value": "; ".join(v["raw"] for v in vals)[:500], "disallowed_values": [], "entity": ""},
                actor=actor, source_type="document", note="Extracted from a document; needs review before approval.")
            store.add_evidence(org_id, project_id, claim["claim_id"],
                               {"kind": "document_chunk", "doc_id": doc_id, "chunk_id": ch["chunk_id"], "quote": sent}, actor)
            n += 1
            if n >= MAX_CLAIMS_PER_DOC:
                return n
    return n


# ------------------------------------------------------------------------------ entry points
def ingest_bytes(org_id: str, project_id: str, *, kind: str, filename: str, data: bytes, actor: str,
                 title: str = "", source_ref: str = "", extra_meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if kind not in KINDS:
        raise IngestError(f"kind must be one of {', '.join(KINDS)}.")
    if not data:
        raise IngestError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise IngestError(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    digest = sha256(data)
    dup = store.find_document_by_hash(org_id, project_id, digest)
    if dup:
        return {**dup, "duplicate": True}
    sections, md = extract(kind, data, filename)
    full, chunk_rows = chunk(sections)
    model = embed(chunk_rows)
    md = {**md, **(extra_meta or {}), "filename": filename, "characters": len(full), "words": len(full.split())}
    doc = store.save_document(org_id, project_id, {
        "kind": kind, "title": title or md.get("title") or filename, "source_ref": source_ref or filename, "sha256": digest,
        "size_bytes": len(data), "status": "ready", "metadata": md, "sections": len(sections), "embeddings": model,
        "created_by": actor}, chunk_rows)
    rows = store.chunks(org_id, project_id, doc["doc_id"])
    n = propose_claims(org_id, project_id, doc["doc_id"], rows, actor, facts.place_names())
    store.set_document_claims(doc["doc_id"], n)
    return {**store.get_document(org_id, project_id, doc["doc_id"]), "duplicate": False}  # type: ignore[dict-item]


def decode_b64(content: str) -> bytes:
    try:
        return base64.b64decode(content, validate=True)
    except Exception:  # noqa: BLE001
        raise IngestError("content_base64 is not valid base64.")


async def ingest_url(org_id: str, project_id: str, url: str, *, kind: str, actor: str,
                     fetch_fn: Optional[FetchFn] = None) -> Dict[str, Any]:
    """A web page, or (kind=sitemap) up to MAX_SITEMAP_PAGES pages listed in a sitemap on the same host."""
    from urllib.parse import urlsplit

    if not re.match(r"^https?://", url or ""):
        raise IngestError("The URL must start with http:// or https://.")
    close = None
    if fetch_fn is None:
        from app.source_intel.service import default_fetch

        fetch_fn, close = default_fetch()
    try:
        try:
            status, final_url, body = await fetch_fn(url)
        except PermissionError:
            raise IngestError("robots.txt does not allow fetching this URL.")
        except Exception as exc:  # noqa: BLE001
            raise IngestError(f"Could not fetch the URL: {type(exc).__name__}.")
        if not status or status >= 400 or not body:
            raise IngestError(f"The URL returned HTTP {status}.")
        if kind != "sitemap":
            return ingest_bytes(org_id, project_id, kind="html" if kind == "url" else kind, filename=final_url,
                                data=body.encode(), actor=actor, source_ref=final_url,
                                extra_meta={"fetched_url": final_url, "http_status": status})
        host = urlsplit(final_url).hostname
        locs = [u for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body) if urlsplit(u).hostname == host]
        if not locs:
            raise IngestError("No page URLs on the same host were found in the sitemap.")
        docs, errors = [], []
        for u in locs[:MAX_SITEMAP_PAGES]:
            try:
                st, fu, html = await fetch_fn(u)
                if not st or st >= 400 or not html:
                    raise IngestError(f"HTTP {st}")
                docs.append(ingest_bytes(org_id, project_id, kind="html", filename=fu, data=html.encode(), actor=actor,
                                         source_ref=fu, extra_meta={"sitemap": final_url, "http_status": st}))
            except Exception as exc:  # noqa: BLE001 - reported per page
                errors.append({"url": u, "error": str(exc)[:200]})
        return {"sitemap": final_url, "pages_listed": len(locs), "pages_ingested": len(docs),
                "skipped_over_limit": max(0, len(locs) - MAX_SITEMAP_PAGES), "documents": docs, "errors": errors}
    finally:
        if close:
            await close()
