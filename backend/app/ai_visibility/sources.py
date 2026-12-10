"""Normalize what an AI engine reported about its sources into one record per source.

Only provider-returned structure is used. Nothing is inferred from URLs typed into the answer.

Each record says how the source took part in the answer:

``state``
    ``cited_inline``    the answer attaches the source to a specific passage (annotation span,
                        grounding support, citation on a text block, a ``[n]`` marker);
    ``cited_footnote``  the source is listed in the answer's reference section only;
    ``retrieved_only``  the provider shows it retrieved the source (search results, grounding
                        chunks, search-tool results), but the answer does not display it.
``retrieval_state``
    ``observed``        retrieval of this source is visible in the provider's telemetry;
    ``not_observed``    the provider exposes retrieval telemetry, and this source is not in it
                        (a citation with no independently observed retrieval);
    ``unknown``         the provider exposes no retrieval telemetry for this answer. Dristik
                        never claims hidden retrieval activity.
``position``
    1-based order among visibly cited sources: answer order when every visible source has a
    span, otherwise the provider's own list order (``position_basis``). Retrieved-only sources
    have no citation position; ``retrieval_rank`` keeps the provider's result order if given.
``citation_role``
    ``primary`` / ``supporting`` only when the provider maps sources to answer passages (the
    source backing the most passages is primary). ``None`` otherwise: no role is manufactured.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

# Origins that mean "the engine retrieved this" (telemetry), by adapter.
RETRIEVAL_ORIGINS = {"search_result", "web_search_tool_result", "google_search_grounding", "web_search_result",
                     "perplexity_search_result"}
# Origins that mean "visible in the answer, tied to a passage".
INLINE_ORIGINS = {"annotation", "citation"}
# Origins that mean "visible in the reference list".
LIST_ORIGINS = {"native", "reference", "consumer_ui_citations", "consumer_ui_sources", "consumer_ui_links",
                "consumer_ui_links_attached", "dataforseo_citation", "sonar_citation", "ai_overview_reference"}

TRACKING_PARAMS = re.compile(
    r"^(?:utm_[a-z_]+|gclid|gbraid|wbraid|fbclid|msclkid|yclid|dclid|mc_cid|mc_eid|_hsenc|_hsmi|hsctatracking|"
    r"igshid|srsltid|ref|ref_src|referrer|source|spm|trk|trkCampaign|cmpid|campaign_id|ad_id|oly_enc_id|"
    r"oly_anon_id|vero_id|_ga|_gl|s_kwcid|ef_id)$", re.I)
REDIRECT_HOSTS = {"vertexaisearch.cloud.google.com"}
_MULTI_PART_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "ltd.uk", "plc.uk", "me.uk", "co.in", "net.in", "org.in", "gov.in", "ac.in",
    "com.au", "net.au", "org.au", "edu.au", "gov.au", "co.nz", "org.nz", "co.jp", "ne.jp", "or.jp", "ac.jp", "co.kr",
    "com.br", "com.mx", "com.ar", "com.cn", "com.hk", "com.sg", "com.tr", "com.tw", "co.za", "co.il", "com.my",
    "com.ph", "com.pk", "com.ng", "com.eg", "com.sa", "co.id", "com.vn", "co.th",
}
_MARKER = re.compile(r"\[(\d{1,3})\]")


def host_of(url: str) -> str:
    try:
        host = (urlsplit(url if "://" in url else f"//{url}").hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def root_domain(host: str) -> str:
    """Registrable domain (``blog.acme.co.uk`` -> ``acme.co.uk``) with a compact suffix list."""
    parts = [p for p in (host or "").lower().split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    if ".".join(parts[-2:]) in _MULTI_PART_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def canonicalize(url: str) -> Tuple[str, str]:
    """(canonical_url, status). status: normalized | unwrapped | redirect_unresolved | invalid.

    Deterministic only: lower-case scheme and host, ``www.`` and default ports removed, tracking
    parameters dropped, remaining parameters sorted, fragment removed, trailing slash removed
    (except the root). Known wrapper links are unwrapped when the target is in the URL itself;
    opaque redirect links (e.g. Gemini grounding redirects) are kept as-is and marked unresolved.
    """
    raw = (url or "").strip()
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw, "invalid"
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return raw, "invalid"
    host = parts.hostname.lower().rstrip(".")
    if host in REDIRECT_HOSTS:
        return raw, "redirect_unresolved"
    if host in ("google.com", "www.google.com") and parts.path == "/url":
        target = dict(parse_qsl(parts.query)).get("q") or dict(parse_qsl(parts.query)).get("url")
        if target and target.startswith(("http://", "https://")):
            inner, status = canonicalize(unquote(target))
            return inner, "unwrapped" if status != "invalid" else status
    if host.startswith("www."):
        host = host[4:]
    port = parts.port
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                             if not TRACKING_PARAMS.match(k)))
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urlunsplit(("https" if parts.scheme in ("http", "https") else parts.scheme, netloc, path, query, "")), "normalized"


def _sentence_at(text: str, index: Optional[int]) -> str:
    if not text or index is None or index < 0:
        return ""
    index = min(index, len(text) - 1)
    start = max(text.rfind(".", 0, index), text.rfind("\n", 0, index), text.rfind("!", 0, index), text.rfind("?", 0, index))
    end_candidates = [i for i in (text.find(".", index), text.find("\n", index)) if i != -1]
    end = min(end_candidates) + 1 if end_candidates else len(text)
    seg = re.sub(r"\s+", " ", text[start + 1:end]).strip()
    seg = re.sub(r"\(\[[^\]]*\]\([^)]*\)\)|\[[^\]]*\]\(https?://[^)]*\)", "", seg).strip()  # drop markdown links
    return seg[:400]


def _domain_from_title(title: str) -> str:
    t = (title or "").strip().lower()
    return t if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", t) else ""


class _Rec:
    __slots__ = ("url", "canonical", "status", "domain", "title", "snippet", "origins", "segments", "first_span",
                 "list_index", "retrieved", "retrieval_rank", "inline", "listed", "passages")

    def __init__(self, url: str):
        self.url = url
        self.canonical, self.status = canonicalize(url)
        self.domain = host_of(url)
        self.title = ""
        self.snippet = ""
        self.origins: List[str] = []
        self.segments: List[str] = []
        self.first_span: Optional[int] = None
        self.list_index: Optional[int] = None
        self.retrieved = False
        self.retrieval_rank: Optional[int] = None
        self.inline = False
        self.listed = False
        self.passages = 0


# Adapters whose un-labelled ``sources`` are the provider's search results (retrieval telemetry).
SEARCH_RESULT_ADAPTERS = {"perplexity", "perplexity_api", "perplexity_sonar"}


def normalize(raw_content: str, citations: Iterable[str], sources: Iterable[Dict[str, Any]],
              metadata: Optional[Dict[str, Any]] = None, *, adapter_id: str = "") -> Dict[str, Any]:
    """Records for every source of one answer, plus what the provider exposed about them."""
    text = raw_content or ""
    meta = metadata or {}
    recs: Dict[str, _Rec] = {}
    order: List[str] = []

    def rec(url: str) -> Optional[_Rec]:
        url = str(url or "").strip().rstrip(".,;)]>'\"")
        if not url.startswith(("http://", "https://")):
            return None
        key = canonicalize(url)[0]
        if key not in recs:
            recs[key] = _Rec(url)
            order.append(key)
        return recs[key]

    def add_segment(r: _Rec, seg: str, span: Optional[int]) -> None:
        seg = (seg or "").strip()
        if seg and seg not in r.segments and len(r.segments) < 3:
            r.segments.append(seg[:400])
        if span is not None and (r.first_span is None or span < r.first_span):
            r.first_span = span
        r.passages += 1

    citation_list = [str(u) for u in citations or [] if u]
    for i, u in enumerate(citation_list):
        r = rec(u)
        if r is not None and r.list_index is None:
            r.list_index = i
            r.listed = True

    gemini_chunks: Dict[int, _Rec] = {}
    for src in sources or []:
        if not isinstance(src, dict):
            continue
        r = rec(src.get("url") or src.get("link") or src.get("uri") or "")
        if r is None:
            continue
        origin = str(src.get("origin") or ("perplexity_search_result" if adapter_id in SEARCH_RESULT_ADAPTERS
                                           else "source"))
        if origin not in r.origins:
            r.origins.append(origin)
        r.title = r.title or str(src.get("title") or "")[:300]
        snippet = str(src.get("snippet") or src.get("cited_text") or src.get("text") or "")
        if snippet and not r.snippet:
            r.snippet = re.sub(r"\s+", " ", snippet).strip()[:500]
        if src.get("domain") and not r.domain:
            r.domain = host_of(str(src["domain"]))
        if origin in RETRIEVAL_ORIGINS:
            r.retrieved = True
            rank = src.get("rank")
            if isinstance(rank, int) and (r.retrieval_rank is None or rank < r.retrieval_rank):
                r.retrieval_rank = rank
            if origin == "google_search_grounding" and isinstance(src.get("chunk_index"), int):
                gemini_chunks[src["chunk_index"]] = r
        if origin in INLINE_ORIGINS:
            r.inline = True
            start = src.get("start_index")
            start = start if isinstance(start, int) else None
            seg = _sentence_at(text, start) if origin == "annotation" else (
                text[start:src.get("end_index")].strip()[:400] if start is not None and isinstance(src.get("end_index"), int)
                else "")
            add_segment(r, seg, start)
        elif origin in LIST_ORIGINS:
            r.listed = True

    # Gemini: grounding supports map answer segments to chunks -> inline citations.
    for sup in meta.get("grounding_supports") or []:
        if not isinstance(sup, dict):
            continue
        for ci in sup.get("chunk_indices") or []:
            r = gemini_chunks.get(ci)
            if r is not None:
                r.inline = True
                add_segment(r, str(sup.get("text") or ""), sup.get("start_index"))
    # Gemini redirect links carry the publisher domain in the chunk title.
    for r in recs.values():
        if r.status == "redirect_unresolved":
            r.domain = _domain_from_title(r.title) or r.domain

    # Numbered markers ([1], [2]...) referencing the provider's citation list -> inline.
    if citation_list and _MARKER.search(text):
        by_index = {i: recs[canonicalize(u)[0]] for i, u in enumerate(citation_list) if canonicalize(u)[0] in recs}
        for m in _MARKER.finditer(text):
            r = by_index.get(int(m.group(1)) - 1)
            if r is not None:
                r.inline = True
                add_segment(r, _sentence_at(text, m.start()), m.start())

    retrieval_exposed = any(r.retrieved for r in recs.values())
    visible = [recs[k] for k in order if recs[k].inline or recs[k].listed]
    # A source with only a retrieval origin and no visible origin is retrieved-only, even if a
    # provider also put it in its generic citation list. Keep citation lists authoritative:
    # anything in ``citations`` is visible.
    spans_complete = bool(visible) and all(r.first_span is not None for r in visible)
    if spans_complete:
        visible.sort(key=lambda r: r.first_span)
        basis = "answer_order"
    else:
        visible.sort(key=lambda r: (r.list_index if r.list_index is not None else 10_000,
                                    r.first_span if r.first_span is not None else 10_000))
        basis = "provider_list_order"
    passage_data = any(r.passages for r in visible)
    top = max((r.passages for r in visible), default=0)
    primary_key = next((r.canonical for r in visible if r.passages == top), None) if passage_data else None

    out: List[Dict[str, Any]] = []
    for pos, r in enumerate(visible, start=1):
        out.append(_record(r, "cited_inline" if r.inline else "cited_footnote", pos, basis, retrieval_exposed,
                           ("primary" if r.canonical == primary_key else "supporting") if passage_data else None))
    for k in order:
        r = recs[k]
        if not (r.inline or r.listed) and r.retrieved:
            out.append(_record(r, "retrieved_only", None, None, retrieval_exposed, None))
    return {
        "records": out,
        "retrieval_telemetry": "exposed" if retrieval_exposed else "not_exposed",
        "position_basis": basis if visible else None,
        "passage_mapping": "exposed" if passage_data else "not_exposed",
    }


def _record(r: _Rec, state: str, position: Optional[int], basis: Optional[str], retrieval_exposed: bool,
            role: Optional[str]) -> Dict[str, Any]:
    domain = r.domain or host_of(r.url)
    return {
        "url": r.url, "canonical_url": r.canonical, "canonical_status": r.status, "domain": domain,
        "root_domain": root_domain(domain), "title": r.title, "source_snippet": r.snippet,
        "answer_segments": r.segments, "state": state,
        "retrieval_state": ("observed" if r.retrieved else "not_observed") if retrieval_exposed else "unknown",
        "position": position, "position_basis": basis if position else None, "retrieval_rank": r.retrieval_rank,
        "citation_type": {"cited_inline": "inline", "cited_footnote": "footnote"}.get(state),
        "citation_role": role, "passage_count": r.passages, "origins": r.origins,
    }


def visible(records: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [r for r in records if r.get("state") in ("cited_inline", "cited_footnote")]
