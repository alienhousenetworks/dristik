"""AI crawler and retrieval policy matrix (remediation plan §4.3).

Ten signals, each measured from what the crawl actually fetched, each with its
limitation stated. A signal with no data is NOT_MEASURED, never "missing".

Publishing /llms.txt does not make any engine index or cite a site. No major
engine has committed to reading it; the matrix reports it as a signal only.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlparse

from app.crawl.robots import evaluate_robots, parse_robots

# Known AI user agents and what each one does. Purposes are not interchangeable:
# blocking training does not block search retrieval, and vice versa.
AI_CRAWLERS: Dict[str, str] = {
    "GPTBot": "model training (OpenAI)",
    "OAI-SearchBot": "search retrieval (ChatGPT search)",
    "ChatGPT-User": "user-requested fetch (ChatGPT)",
    "ClaudeBot": "model training (Anthropic)",
    "Claude-SearchBot": "search retrieval (Claude)",
    "Claude-User": "user-requested fetch (Claude)",
    "PerplexityBot": "search retrieval (Perplexity)",
    "Perplexity-User": "user-requested fetch (Perplexity)",
    "Google-Extended": "Gemini training/grounding control (does not affect Google Search)",
    "Googlebot": "Google Search and AI Overviews",
    "Bingbot": "Bing search and Copilot",
    "Applebot-Extended": "Apple model training control",
    "CCBot": "Common Crawl (used in many training sets)",
}

_LIMITS = {
    "robots_txt": "robots.txt is advisory. It shows declared policy, not whether a crawler obeys it.",
    "ai_crawler_rules": "Rules are evaluated for the site root. Path-level blocks on other URLs are listed separately.",
    "llms_txt": "No major AI engine has committed to reading llms.txt. Publishing it does not guarantee indexing or citation.",
    "llms_full_txt": "Optional companion file; the same limitation as llms.txt applies.",
    "html_access": "Measured with Dristik's crawler user agent. AI crawlers can receive different responses.",
    "javascript": "Compares raw and rendered text only on pages that were rendered. Many AI fetchers do not run JavaScript.",
    "canonicals": "Canonical tags are hints; engines may choose a different URL to retrieve or cite.",
    "structured_data": "Structured data grounds entity facts; it does not guarantee that an engine uses them.",
    "content_access": "WAF and bot challenges can differ by IP, region and user agent; a clean result here is not a guarantee.",
    "page_freshness": "Freshness signals are declared by the site. They do not show when an engine last fetched a page.",
}


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _row(signal: str, status: str, result: str, evidence: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {
        "signal": signal,
        "status": status,  # PASS | WARN | FAIL | NOT_MEASURED | INFO
        "result": result,
        "evidence": evidence or {},
        "limitation": _LIMITS[signal],
    }


def _host(url: str) -> str:
    host = urlparse(url if "://" in (url or "") else f"https://{url}").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _norm(url: str) -> str:
    p = urlparse(url)
    return f"{_host(url)}{p.path.rstrip('/') or '/'}"


def validate_llms_txt(content: str, site_host: str, crawled: Dict[str, int], brand: str = "") -> Dict[str, Any]:
    """Validity (format) and accuracy (links resolve to real pages, title names the brand)."""
    text = (content or "").strip()
    issues: List[str] = []
    if not text:
        return {"valid": False, "issues": ["empty file"], "links": 0, "accurate_links": None}
    if re.match(r"\s*<(?:!doctype|html)", text, re.I):
        return {"valid": False, "issues": ["served HTML, not a text file (likely a soft 404)"], "links": 0, "accurate_links": None}
    first = text.splitlines()[0].strip()
    if not first.startswith("# "):
        issues.append("first line is not a Markdown H1 title")
    links = re.findall(r"\]\((https?://[^)\s]+)\)", text)
    if not links:
        issues.append("no Markdown links to site pages")
    own = [u for u in links if _host(u) == site_host or _host(u).endswith("." + site_host)]
    checked = [u for u in own if _norm(u) in crawled]
    broken = [u for u in checked if crawled[_norm(u)] >= 400]
    accurate = None
    if checked:
        accurate = round((len(checked) - len(broken)) / len(checked) * 100.0, 1)
        if broken:
            issues.append(f"{len(broken)} linked page(s) returned an error")
    if brand and first.startswith("# ") and brand.lower().split()[0] not in first.lower():
        issues.append("title does not name the brand")
    return {
        "valid": not any(i.startswith(("first line", "served HTML")) for i in issues),
        "issues": issues,
        "title": first[2:].strip() if first.startswith("# ") else None,
        "links": len(links),
        "own_links": len(own),
        "links_checked_against_crawl": len(checked),
        "broken_links": broken[:10],
        "accurate_links_pct": accurate,
    }


def build_crawler_policy_matrix(manifest: Any, pages: Sequence[Any], brand: str = "") -> Dict[str, Any]:
    pages = list(pages or [])
    base = _get(manifest, "base_url") or (pages[0].url if pages else "")
    site_host = _host(base or "")
    rows: List[Dict[str, Any]] = []

    # 1. robots.txt
    r_status = str(_get(manifest, "robots_txt_status") or "NOT_MEASURED").upper()
    robots = _get(manifest, "robots_txt_content") or ""
    if r_status == "PRESENT" and robots:
        groups = parse_robots(robots)
        rows.append(_row("robots_txt", "PASS", f"Fetched and parsed: {len(groups)} user-agent group(s).",
                         {"groups": len(groups), "bytes": len(robots)}))
    elif r_status == "MISSING":
        rows.append(_row("robots_txt", "INFO", "No robots.txt (explicit 404/410): every crawler is allowed by default."))
    else:
        rows.append(_row("robots_txt", "NOT_MEASURED", "robots.txt could not be fetched; policy unknown."))

    # 2. AI crawler rules
    if r_status in ("PRESENT", "MISSING"):
        bots = []
        for bot, purpose in AI_CRAWLERS.items():
            allowed = True if r_status == "MISSING" or not robots else evaluate_robots(robots, "/", user_agent=bot).allowed
            path_blocks = []
            if robots and allowed:
                for page in pages[:50]:
                    path = urlparse(page.url or "").path or "/"
                    if path != "/" and not evaluate_robots(robots, path, user_agent=bot).allowed:
                        path_blocks.append(path)
            bots.append({"user_agent": bot, "purpose": purpose, "root_allowed": allowed, "blocked_paths": path_blocks[:10]})
        blocked = [b["user_agent"] for b in bots if not b["root_allowed"]]
        retrieval_blocked = [b for b in blocked if "retrieval" in AI_CRAWLERS[b] or "user-requested" in AI_CRAWLERS[b]
                             or b in ("Googlebot", "Bingbot")]
        status = "FAIL" if retrieval_blocked else "WARN" if blocked else "PASS"
        rows.append(_row("ai_crawler_rules", status,
                         f"{len(bots) - len(blocked)} of {len(bots)} AI user agents allowed at the root"
                         + (f"; retrieval blocked for {', '.join(retrieval_blocked)}" if retrieval_blocked else ""),
                         {"crawlers": bots}))
    else:
        rows.append(_row("ai_crawler_rules", "NOT_MEASURED", "No robots.txt result, so per-crawler rules were not evaluated."))

    crawled_status = {_norm(p.url): int(_get(p, "status_code", 200) or 200) for p in pages if _get(p, "url")}

    # 3. llms.txt
    l_status = str(_get(manifest, "llms_txt_status") or "NOT_MEASURED").upper()
    l_content = _get(manifest, "llms_txt_content")
    if l_status == "PRESENT" and l_content:
        check = validate_llms_txt(l_content, site_host, crawled_status, brand)
        status = "PASS" if check["valid"] and not check["issues"] else "WARN" if check["valid"] else "FAIL"
        rows.append(_row("llms_txt", status, "Published" + ("; " + "; ".join(check["issues"]) if check["issues"] else "; valid format"), check))
    elif l_status == "PRESENT":
        rows.append(_row("llms_txt", "INFO", "Published (2xx); content was not stored on this run, so validity was not checked."))
    elif l_status == "MISSING":
        rows.append(_row("llms_txt", "INFO", "Not published (explicit 404/410). Optional; see limitation."))
    else:
        rows.append(_row("llms_txt", "NOT_MEASURED", "Not probed or probe failed."))

    # 4. llms-full.txt
    f_status = str(_get(manifest, "llms_full_txt_status") or "NOT_MEASURED").upper()
    f_content = _get(manifest, "llms_full_txt_content")
    if f_status == "PRESENT" and f_content:
        full = validate_llms_txt(f_content, site_host, crawled_status, brand)
        consistent = None
        if l_content:
            main = validate_llms_txt(l_content, site_host, crawled_status, brand)
            consistent = bool(main.get("title")) and main.get("title") == full.get("title")
        full["title_matches_llms_txt"] = consistent
        status = "PASS" if full["valid"] and consistent is not False else "WARN"
        rows.append(_row("llms_full_txt", status,
                         "Published" + ("; title differs from llms.txt" if consistent is False else ""), full))
    elif f_status == "MISSING":
        rows.append(_row("llms_full_txt", "INFO", "Not published (explicit 404/410). Optional."))
    else:
        rows.append(_row("llms_full_txt", "NOT_MEASURED", "Not probed or probe failed."))

    # 5. HTML access
    if pages:
        ok = sum(1 for p in pages if 200 <= int(_get(p, "status_code", 200) or 200) < 300)
        rows.append(_row("html_access", "PASS" if ok == len(pages) else "WARN",
                         f"{ok} of {len(pages)} crawled page(s) returned 2xx.", {"ok": ok, "total": len(pages)}))
    else:
        rows.append(_row("html_access", "NOT_MEASURED", "No pages were crawled."))

    # 6. JavaScript parity
    pairs = []
    for p in pages:
        raw, rendered = _get(p, "raw_html"), _get(p, "rendered_html")
        if raw and rendered:
            strip = lambda h: len(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h))).strip())
            r_len, d_len = strip(raw), strip(rendered)
            pairs.append({"url": p.url, "raw_text_chars": r_len, "rendered_text_chars": d_len,
                          "raw_share_pct": round(r_len / d_len * 100.0, 1) if d_len else None})
    if pairs:
        low = [x for x in pairs if x["raw_share_pct"] is not None and x["raw_share_pct"] < 50.0]
        rows.append(_row("javascript", "FAIL" if len(low) > len(pairs) / 2 else "WARN" if low else "PASS",
                         f"{len(low)} of {len(pairs)} rendered page(s) expose under half their text without JavaScript.",
                         {"pages": pairs[:20]}))
    else:
        rows.append(_row("javascript", "NOT_MEASURED", "No page had both raw and rendered HTML; parity not measured."))

    # 7. Canonicals
    if pages:
        off = [p.url for p in pages if str(_get(p, "canonical_status", "self") or "self").lower() not in ("self", "none", "")]
        conflicts = list(_get(manifest, "canonical_conflicts") or [])
        rows.append(_row("canonicals", "WARN" if (off or conflicts) else "PASS",
                         f"{len(off)} page(s) canonicalise elsewhere; {len(conflicts)} canonical conflict(s).",
                         {"non_self_canonical": off[:20], "conflicts": conflicts[:10]}))
    else:
        rows.append(_row("canonicals", "NOT_MEASURED", "No pages were crawled."))

    # 8. Structured data
    if pages:
        with_ld = sum(1 for p in pages if (_get(p, "raw_schema") or _get(p, "structured_data")))
        rows.append(_row("structured_data", "PASS" if with_ld else "WARN",
                         f"{with_ld} of {len(pages)} page(s) carry JSON-LD. Entity grounding is scored by the entity graph.",
                         {"pages_with_jsonld": with_ld}))
    else:
        rows.append(_row("structured_data", "NOT_MEASURED", "No pages were crawled."))

    # 9. Content access (WAF, auth, rate limiting)
    if pages:
        blocked = []
        for p in pages:
            code = int(_get(p, "status_code", 200) or 200)
            headers = {str(k).lower(): str(v).lower() for k, v in (_get(p, "response_headers") or {}).items()}
            challenge = "cf-mitigated" in headers or headers.get("server", "").startswith("akamaighost") and code == 403
            if code in (401, 403, 407, 429, 503) or challenge:
                blocked.append({"url": p.url, "status": code, "challenge": bool(challenge)})
        rows.append(_row("content_access", "FAIL" if blocked else "PASS",
                         f"{len(blocked)} page(s) answered with an auth wall, block, rate limit or challenge.",
                         {"blocked": blocked[:20]}))
    else:
        rows.append(_row("content_access", "NOT_MEASURED", "No pages were crawled."))

    # 10. Page freshness
    if pages:
        fresh = 0
        for p in pages:
            headers = {str(k).lower() for k in (_get(p, "response_headers") or {})}
            schema = str(_get(p, "raw_schema") or _get(p, "structured_data") or "")
            if "last-modified" in headers or "datemodified" in schema.lower() or "etag" in headers:
                fresh += 1
        rows.append(_row("page_freshness", "PASS" if fresh == len(pages) else "WARN" if fresh else "FAIL",
                         f"{fresh} of {len(pages)} page(s) declare Last-Modified, ETag or dateModified.",
                         {"with_freshness_signal": fresh}))
    else:
        rows.append(_row("page_freshness", "NOT_MEASURED", "No pages were crawled."))

    measured = [r for r in rows if r["status"] != "NOT_MEASURED"]
    return {
        "signals": rows,
        "measured": len(measured),
        "total": len(rows),
        "note": "Each signal is measured independently. Publishing llms.txt does not guarantee AI indexing or citation.",
    }
