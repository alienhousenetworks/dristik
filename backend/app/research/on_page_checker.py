"""On-Demand On-Page SEO Checker.

Inspects a target URL against a target keyword:
1. Fetches the live page safely (SSRF-validated via ``app.core.security.ssrf.is_safe_url``)
   and runs deterministic on-page checks (title, meta description, H1/H2 structure,
   keyword placement, word count, canonical, JSON-LD schema, image alt coverage).
2. Optionally benchmarks against Google SERP top-10 via DataForSEO (when connected)
   to surface current rank, competitor titles, and missing high-frequency SERP terms.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from app.core.security.ssrf import is_safe_url
from app.research import client

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "your", "have", "what", "how",
    "best", "guide", "about", "into", "more", "than", "when", "where", "which", "will",
    "their", "there", "they", "been", "were", "also", "over", "only", "most", "some",
}


def _tokens(text: str) -> List[str]:
    return [t for t in re.findall(r"[a-z0-9]{3,}", (text or "").lower()) if t not in _STOPWORDS]


def _fetch_html(url: str, timeout: float = 15.0) -> Dict[str, Any]:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL must start with http:// or https://.")
    safe, reason = is_safe_url(url)
    if not safe:
        raise ValueError(f"URL blocked by SSRF policy: {reason}")

    current = url
    with httpx.Client(timeout=timeout, follow_redirects=False, headers={"User-Agent": "DristikOnPageChecker/1.0"}) as http:
        for _ in range(5):
            resp = http.get(current)
            if resp.is_redirect and resp.headers.get("location"):
                nxt = str(resp.url.join(resp.headers["location"]))
                ok, why = is_safe_url(nxt)
                if not ok:
                    raise ValueError(f"Redirect blocked by SSRF policy: {why}")
                current = nxt
                continue
            return {
                "final_url": str(resp.url),
                "status_code": resp.status_code,
                "html": resp.text[:500_000],
            }
    raise ValueError("Too many redirects while fetching target URL.")


def _extract_page_signals(html: str, final_url: str, keyword: str) -> Dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    meta_desc_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    meta_desc = str(meta_desc_tag.get("content") or "").strip() if meta_desc_tag else ""
    canonical_tag = soup.find("link", attrs={"rel": lambda v: v and "canonical" in [x.lower() for x in (v if isinstance(v, list) else [v])]})
    canonical = str(canonical_tag.get("href") or "").strip() if canonical_tag else ""
    h1s = [h.get_text(" ", strip=True) for h in soup.find_all("h1") if h.get_text(strip=True)]
    h2s = [h.get_text(" ", strip=True) for h in soup.find_all("h2") if h.get_text(strip=True)]

    schema_types: List[str] = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(script.string or "")
            items = data if isinstance(data, list) else [data]
            for obj in items:
                if isinstance(obj, dict):
                    if isinstance(obj.get("@graph"), list):
                        for node in obj["@graph"]:
                            if isinstance(node, dict) and node.get("@type"):
                                schema_types.append(str(node["@type"]))
                    elif obj.get("@type"):
                        schema_types.append(str(obj["@type"]))
        except Exception:
            continue

    images = soup.find_all("img")
    images_missing_alt = sum(1 for img in images if not str(img.get("alt") or "").strip())

    # Remove non-visible tags before counting body words
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    body_text = soup.get_text(" ", strip=True)
    words = re.findall(r"\b\w+\b", body_text)
    word_count = len(words)
    first_100 = " ".join(words[:100]).lower()

    kw = keyword.strip().lower()
    kw_count = len(re.findall(re.escape(kw), body_text.lower())) if kw else 0
    density = round((kw_count / max(word_count, 1)) * 100, 2) if kw else 0.0
    slug = urlparse(final_url).path.lower()
    kw_slug_tokens = [t for t in re.findall(r"[a-z0-9]+", kw) if len(t) > 2]

    return {
        "final_url": final_url,
        "title": title,
        "title_length": len(title),
        "meta_description": meta_desc,
        "meta_description_length": len(meta_desc),
        "canonical": canonical,
        "h1_count": len(h1s),
        "h1s": h1s[:5],
        "h2_count": len(h2s),
        "h2s": h2s[:12],
        "word_count": word_count,
        "schema_types": sorted(set(schema_types)),
        "images_total": len(images),
        "images_missing_alt": images_missing_alt,
        "keyword_in_title": kw in title.lower() if kw else False,
        "keyword_in_meta": kw in meta_desc.lower() if kw else False,
        "keyword_in_h1": any(kw in h.lower() for h in h1s) if kw else False,
        "keyword_in_first_100_words": kw in first_100 if kw else False,
        "keyword_in_url": bool(kw_slug_tokens and all(t in slug for t in kw_slug_tokens)),
        "keyword_occurrences": kw_count,
        "keyword_density_pct": density,
        "_body_tokens": set(_tokens(body_text)),
    }


def _serp_benchmark(org_id: str, keyword: str, market: Dict[str, Any], target_url: str, refresh: bool) -> Dict[str, Any]:
    res = client.call(
        org_id,
        "/v3/serp/google/organic/live/advanced",
        [{
            "keyword": keyword,
            "location_code": market["location_code"],
            "language_code": market["language_code"],
            "device": market.get("device", "desktop"),
            "depth": 20,
        }],
        refresh=refresh,
    )
    meta = client.envelope_meta(res, "DataForSEO Google Organic SERP")
    if meta["status"] != "ESTIMATED":
        return {"meta": meta, "current_rank": None, "top_results": [], "serp_terms": []}

    target_host = urlparse(target_url).netloc.lower().removeprefix("www.")
    top_results: List[Dict[str, Any]] = []
    term_counts: Counter[str] = Counter()
    current_rank: Optional[int] = None

    for item in client.first_items(res):
        if item.get("type") != "organic":
            continue
        rank = item.get("rank_group")
        u = str(item.get("url") or "")
        title = str(item.get("title") or "")
        desc = str(item.get("description") or "")
        if current_rank is None and urlparse(u).netloc.lower().removeprefix("www.") == target_host:
            current_rank = int(rank) if isinstance(rank, (int, float)) else None
        if len(top_results) < 10:
            top_results.append({
                "rank": int(rank) if isinstance(rank, (int, float)) else len(top_results) + 1,
                "url": u,
                "domain": item.get("domain"),
                "title": title,
                "description": desc,
            })
            for tok in set(_tokens(f"{title} {desc}")):
                term_counts[tok] += 1

    serp_terms = [{"term": t, "serp_frequency": c} for t, c in term_counts.most_common(20) if c >= 2]
    return {
        "meta": meta,
        "current_rank": current_rank,
        "top_results": top_results,
        "serp_terms": serp_terms,
    }


def check_on_page(
    org_id: str,
    url: str,
    target_keyword: str,
    market: Dict[str, Any],
    *,
    refresh: bool = False,
) -> Dict[str, Any]:
    """Run deterministic on-page SEO checks + optional SERP top-10 benchmark."""
    kw = (target_keyword or "").strip()
    if not kw:
        raise ValueError("Target keyword is required.")

    fetched = _fetch_html(url)
    signals = _extract_page_signals(fetched["html"], fetched["final_url"], kw)
    body_tokens: set[str] = signals.pop("_body_tokens")
    serp = _serp_benchmark(org_id, kw, market, fetched["final_url"], refresh=refresh)

    checks: List[Dict[str, Any]] = []

    def add_check(check_id: str, category: str, passed: bool, severity: str, title: str, detail: str):
        checks.append({
            "id": check_id,
            "category": category,
            "status": "PASS" if passed else severity,
            "passed": passed,
            "title": title,
            "detail": detail,
        })

    add_check(
        "http_200", "technical", fetched["status_code"] == 200, "CRITICAL",
        "HTTP 200 status", f"Page returned HTTP {fetched['status_code']}.",
    )
    add_check(
        "title_length", "meta", 30 <= signals["title_length"] <= 60, "MEDIUM",
        "Title tag length (30–60 chars)",
        f"Title is {signals['title_length']} characters." if signals["title"] else "Missing <title> tag.",
    )
    add_check(
        "keyword_in_title", "keyword", signals["keyword_in_title"], "HIGH",
        "Target keyword in title tag",
        f"Exact phrase '{kw}' {'found' if signals['keyword_in_title'] else 'not found'} in <title>.",
    )
    add_check(
        "meta_description", "meta", 70 <= signals["meta_description_length"] <= 160, "MEDIUM",
        "Meta description length (70–160 chars)",
        f"Meta description is {signals['meta_description_length']} characters."
        if signals["meta_description"] else "Missing meta description.",
    )
    add_check(
        "keyword_in_h1", "headings", signals["h1_count"] == 1 and signals["keyword_in_h1"], "HIGH",
        "Single H1 containing target keyword",
        f"Found {signals['h1_count']} H1 tag(s); keyword {'present' if signals['keyword_in_h1'] else 'missing'}.",
    )
    add_check(
        "keyword_in_intro", "content", signals["keyword_in_first_100_words"], "MEDIUM",
        "Target keyword in first 100 words",
        "Keyword appears in opening copy." if signals["keyword_in_first_100_words"] else "Introduce the target keyword early in the opening paragraph.",
    )
    add_check(
        "word_count", "content", signals["word_count"] >= 300, "MEDIUM",
        "Sufficient body content (≥300 words)",
        f"Extracted {signals['word_count']} visible words.",
    )
    add_check(
        "canonical", "technical", bool(signals["canonical"]), "MEDIUM",
        "Canonical URL declared",
        f"Canonical: {signals['canonical']}" if signals["canonical"] else "No <link rel='canonical'> tag found.",
    )
    add_check(
        "schema", "structured_data", bool(signals["schema_types"]), "MEDIUM",
        "Structured data (JSON-LD) present",
        f"Detected: {', '.join(signals['schema_types'])}" if signals["schema_types"] else "No JSON-LD structured data detected.",
    )
    add_check(
        "image_alt", "accessibility", signals["images_missing_alt"] == 0, "LOW",
        "Image alt text coverage",
        f"{signals['images_missing_alt']} of {signals['images_total']} image(s) missing alt attributes.",
    )

    missing_serp_terms = [
        t for t in serp["serp_terms"]
        if t["term"] not in body_tokens and t["term"] not in kw.lower()
    ][:12]

    passed_count = sum(1 for c in checks if c["passed"])
    score = round((passed_count / len(checks)) * 100) if checks else 0

    return {
        "url": fetched["final_url"],
        "http_status": fetched["status_code"],
        "target_keyword": kw,
        "market": market,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "measurement_status": "MEASURED",
        "on_page_score": score,
        "passed_checks": passed_count,
        "total_checks": len(checks),
        "signals": signals,
        "checks": checks,
        "serp_benchmark": {
            "meta": serp["meta"],
            "current_rank": serp["current_rank"],
            "top_results": serp["top_results"],
            "missing_serp_terms": missing_serp_terms,
        },
    }
