"""
Whole-site index built by the deep crawl.

The audit crawl reads a sample of pages in depth. This index reads every page the deep crawl reaches,
cheaply, and keeps it across crawls so that:

* site-wide defects are counted over the whole site, not a sample (duplicate titles, noindexed pages in
  the sitemap, orphans, thin pages, broken sitemap URLs, canonicals pointing elsewhere);
* a recrawl is incremental: unchanged pages answer 304 to a conditional request, and the content hash
  shows which pages really changed since the last crawl;
* findings are ordered by the Search Console traffic on the affected pages when it is connected.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

_WS = re.compile(r"\s+")
THIN_WORDS = 200
EXAMPLES = 25

_SCHEMA = """
CREATE TABLE IF NOT EXISTS site_pages (
    org_id TEXT NOT NULL, origin TEXT NOT NULL, url TEXT NOT NULL,
    last_job_id TEXT, http_status INTEGER, final_url TEXT, content_type TEXT,
    title TEXT, meta_description TEXT, canonical TEXT, noindex INTEGER NOT NULL DEFAULT 0,
    h1_count INTEGER, h1 TEXT, word_count INTEGER, content_hash TEXT, lang TEXT,
    schema_types TEXT, etag TEXT, last_modified TEXT,
    in_sitemap INTEGER NOT NULL DEFAULT 0, sitemap_lastmod TEXT,
    first_seen TEXT NOT NULL, last_crawled TEXT, last_changed TEXT,
    PRIMARY KEY (org_id, origin, url)
);
CREATE INDEX IF NOT EXISTS idx_site_pages_job ON site_pages(org_id, origin, last_job_id);
CREATE TABLE IF NOT EXISTS site_links (
    job_id TEXT NOT NULL, src TEXT NOT NULL, dst TEXT NOT NULL,
    PRIMARY KEY (job_id, dst, src)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_schema(db: sqlite3.Connection) -> None:
    db.executescript(_SCHEMA)
    cols = {r[1] for r in db.execute("PRAGMA table_info(site_pages)").fetchall()}
    # render_mode: static | rendered | render_failed. raw_word_count: words in the HTML before any script
    # runs, which is all AI crawlers (GPTBot, ClaudeBot, PerplexityBot) read: they do not execute JavaScript.
    for col, ddl in (("render_mode", "TEXT"), ("raw_word_count", "INTEGER")):
        if col not in cols:
            db.execute(f"ALTER TABLE site_pages ADD COLUMN {col} {ddl}")


def extract_signals(html: str) -> Dict[str, Any]:
    """The per-page facts the site-wide checks need. Cheap: one parse, no rendering."""
    soup = BeautifulSoup(html or "", "html.parser")
    robots = " ".join((m.get("content") or "") for m in soup.find_all("meta", attrs={"name": re.compile("^(robots|googlebot)$", re.I)}))
    title = _WS.sub(" ", soup.title.get_text(" ", strip=True)) if soup.title else ""
    meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    canonical = soup.find("link", rel=lambda v: v and "canonical" in (v if isinstance(v, list) else [v]))
    h1s = [_WS.sub(" ", h.get_text(" ", strip=True)) for h in soup.find_all("h1")]
    types: List[str] = []
    for s in soup.find_all("script", attrs={"type": "application/ld+json"}):
        types += re.findall(r'"@type"\s*:\s*"([A-Za-z]+)"', s.string or "")
    html_tag = soup.find("html")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    text = _WS.sub(" ", soup.get_text(" ", strip=True))
    return {
        "title": title[:300] or None,
        "meta_description": ((meta.get("content") or "").strip()[:500] or None) if meta else None,
        "canonical": ((canonical.get("href") or "").strip() or None) if canonical else None,
        "noindex": 1 if "noindex" in robots.lower() else 0,
        "h1_count": len(h1s),
        "h1": (h1s[0][:300] if h1s else None),
        "word_count": len(text.split()),
        "content_hash": hashlib.sha256(text.lower().encode()).hexdigest()[:32] if text else None,
        "lang": (html_tag.get("lang") if html_tag else None) or None,
        "schema_types": ",".join(sorted(set(types))) or None,
    }


def conditional_headers(db: sqlite3.Connection, org_id: str, origin: str, url: str) -> Dict[str, str]:
    row = db.execute("SELECT etag, last_modified FROM site_pages WHERE org_id=? AND origin=? AND url=?",
                     (org_id, origin, url)).fetchone()
    headers: Dict[str, str] = {}
    if row:
        if row["etag"]:
            headers["If-None-Match"] = row["etag"]
        if row["last_modified"]:
            headers["If-Modified-Since"] = row["last_modified"]
    return headers


def mark_sitemap(db: sqlite3.Connection, org_id: str, origin: str, entries: Iterable[tuple]) -> None:
    now = _now()
    for url, lastmod in entries:
        db.execute(
            "INSERT INTO site_pages(org_id, origin, url, in_sitemap, sitemap_lastmod, first_seen) VALUES(?,?,?,1,?,?) "
            "ON CONFLICT(org_id, origin, url) DO UPDATE SET in_sitemap=1, sitemap_lastmod=excluded.sitemap_lastmod",
            (org_id, origin, url, lastmod, now))


def reset_sitemap_flags(db: sqlite3.Connection, org_id: str, origin: str) -> None:
    db.execute("UPDATE site_pages SET in_sitemap=0 WHERE org_id=? AND origin=?", (org_id, origin))


def record_page(db: sqlite3.Connection, org_id: str, origin: str, job_id: str, url: str, *, http_status: int,
                final_url: Optional[str], content_type: str = "", headers: Optional[Dict[str, str]] = None,
                signals: Optional[Dict[str, Any]] = None, render_mode: str = "static",
                raw_word_count: Optional[int] = None) -> bool:
    """Store one fetched page. Returns True when the content changed since the last crawl."""
    now = _now()
    s = signals or {}
    h = {k.lower(): v for k, v in (headers or {}).items()}
    prev = db.execute("SELECT content_hash, http_status FROM site_pages WHERE org_id=? AND origin=? AND url=?",
                      (org_id, origin, url)).fetchone()
    changed = prev is None or prev["content_hash"] != s.get("content_hash") or prev["http_status"] != http_status
    db.execute(
        """INSERT INTO site_pages(org_id, origin, url, last_job_id, http_status, final_url, content_type, title,
               meta_description, canonical, noindex, h1_count, h1, word_count, content_hash, lang, schema_types,
               etag, last_modified, first_seen, last_crawled, last_changed)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(org_id, origin, url) DO UPDATE SET last_job_id=excluded.last_job_id,
               http_status=excluded.http_status, final_url=excluded.final_url, content_type=excluded.content_type,
               title=excluded.title, meta_description=excluded.meta_description, canonical=excluded.canonical,
               noindex=excluded.noindex, h1_count=excluded.h1_count, h1=excluded.h1, word_count=excluded.word_count,
               content_hash=excluded.content_hash, lang=excluded.lang, schema_types=excluded.schema_types,
               etag=excluded.etag, last_modified=excluded.last_modified, last_crawled=excluded.last_crawled,
               last_changed=CASE WHEN ? THEN excluded.last_crawled ELSE site_pages.last_changed END""",
        (org_id, origin, url, job_id, http_status, final_url, content_type, s.get("title"), s.get("meta_description"),
         s.get("canonical"), int(s.get("noindex") or 0), s.get("h1_count"), s.get("h1"), s.get("word_count"),
         s.get("content_hash"), s.get("lang"), s.get("schema_types"), h.get("etag"), h.get("last-modified"),
         now, now, now if changed else None, 1 if changed else 0))
    db.execute("UPDATE site_pages SET render_mode=?, raw_word_count=? WHERE org_id=? AND origin=? AND url=?",
               (render_mode, raw_word_count if raw_word_count is not None else s.get("word_count"), org_id, origin, url))
    return changed


def mark_unchanged(db: sqlite3.Connection, org_id: str, origin: str, job_id: str, url: str) -> List[str]:
    """A 304 answer: the stored facts are still current. Carries the page's links over from its last crawl
    (a 304 has no body) and returns them so the crawl can still follow them."""
    prev = db.execute("SELECT last_job_id FROM site_pages WHERE org_id=? AND origin=? AND url=?",
                      (org_id, origin, url)).fetchone()
    links: List[str] = []
    if prev and prev["last_job_id"] and prev["last_job_id"] != job_id:
        links = [r["dst"] for r in db.execute("SELECT dst FROM site_links WHERE job_id=? AND src=?",
                                               (prev["last_job_id"], url))]
        record_links(db, job_id, url, links)
    db.execute("UPDATE site_pages SET last_job_id=?, last_crawled=? WHERE org_id=? AND origin=? AND url=?",
               (job_id, _now(), org_id, origin, url))
    return links


def record_links(db: sqlite3.Connection, job_id: str, src: str, dsts: Iterable[str]) -> None:
    db.executemany("INSERT OR IGNORE INTO site_links(job_id, src, dst) VALUES(?,?,?)",
                   [(job_id, src, d) for d in set(dsts) if d != src])


def _path(url: str) -> str:
    return (urlsplit(url).path.rstrip("/") or "/").lower()


def site_findings(db: sqlite3.Connection, org_id: str, origin: str, job_id: str,
                  page_demand: Optional[Dict[str, Dict[str, float]]] = None) -> Dict[str, Any]:
    """Site-wide defects over every page this crawl reached, worst-traffic-first examples."""
    rows = [dict(r) for r in db.execute(
        "SELECT * FROM site_pages WHERE org_id=? AND origin=? AND (last_job_id=? OR in_sitemap=1)",
        (org_id, origin, job_id)).fetchall()]
    crawled = [r for r in rows if r.get("last_job_id") == job_id and r.get("http_status")]
    html_ok = [r for r in crawled if r["http_status"] == 200 and "html" in (r.get("content_type") or "html")]
    indexable = [r for r in html_ok if not r["noindex"] and (not r.get("canonical") or _path(r["canonical"]) == _path(r["url"]))]
    inlinks: Dict[str, int] = defaultdict(int)
    for link in db.execute("SELECT dst, COUNT(*) AS n FROM site_links WHERE job_id=? GROUP BY dst", (job_id,)):
        inlinks[link["dst"]] = link["n"]

    demand = {}
    for u, m in (page_demand or {}).items():
        demand[_path(u)] = demand.get(_path(u), 0.0) + float(m.get("clicks") or 0.0)

    def clicks(url: str) -> float:
        return demand.get(_path(url), 0.0)

    def finding(key: str, title: str, severity: str, urls: List[str], fix: str) -> Optional[Dict[str, Any]]:
        if not urls:
            return None
        urls = sorted(set(urls), key=lambda u: -clicks(u))
        return {"key": key, "title": title, "severity": severity, "affected": len(urls),
                "clicks_at_stake": round(sum(clicks(u) for u in urls), 1) if demand else None,
                "examples": urls[:EXAMPLES], "fix": fix}

    def duplicates(field: str) -> List[str]:
        groups: Dict[str, List[str]] = defaultdict(list)
        for r in indexable:
            v = (r.get(field) or "").strip().lower()
            if v:
                groups[v].append(r["url"])
        return [u for us in groups.values() if len(us) > 1 for u in us]

    sitemap = [r for r in rows if r["in_sitemap"]]
    out = [
        finding("missing_title", "Pages without a <title>", "HIGH",
                [r["url"] for r in indexable if not r.get("title")], "Give every indexable page a unique, descriptive title."),
        finding("duplicate_title", "Indexable pages sharing the same title", "MEDIUM", duplicates("title"),
                "Make each title specific to the page's own topic."),
        finding("missing_meta_description", "Pages without a meta description", "LOW",
                [r["url"] for r in indexable if not r.get("meta_description")], "Write a page-specific meta description."),
        finding("duplicate_meta_description", "Indexable pages sharing the same meta description", "LOW",
                duplicates("meta_description"), "Write a page-specific meta description."),
        finding("missing_h1", "Pages without an H1", "MEDIUM", [r["url"] for r in indexable if not r.get("h1_count")],
                "Add one H1 that states the page's topic."),
        finding("multiple_h1", "Pages with more than one H1", "LOW",
                [r["url"] for r in indexable if (r.get("h1_count") or 0) > 1], "Keep one H1; demote the others to H2."),
        finding("thin_content", f"Indexable pages under {THIN_WORDS} words", "MEDIUM",
                [r["url"] for r in indexable if (r.get("word_count") or 0) < THIN_WORDS and _path(r["url"]) != "/"],
                "Expand with information searchers need, consolidate, or noindex the page."),
        finding("duplicate_content", "Indexable pages with identical body text", "HIGH",
                [u for h, us in _group(indexable, "content_hash").items() if h and len(us) > 1 for u in us],
                "Consolidate duplicates with a canonical or a 301 to the preferred URL."),
        finding("sitemap_non_200", "Sitemap URLs that do not return 200", "HIGH",
                [r["url"] for r in sitemap if r.get("http_status") and r["http_status"] != 200],
                "List only live, final URLs in the sitemap; fix or remove the rest."),
        finding("sitemap_noindex", "Sitemap URLs marked noindex", "HIGH",
                [r["url"] for r in sitemap if r.get("noindex")],
                "Either remove noindex (if the page should rank) or remove the URL from the sitemap."),
        finding("sitemap_canonicalised", "Sitemap URLs whose canonical points elsewhere", "MEDIUM",
                [r["url"] for r in sitemap if r.get("canonical") and _path(r["canonical"]) != _path(r["url"])],
                "List the canonical URL in the sitemap instead."),
        finding("orphan_pages", "Sitemap pages with no internal link pointing to them", "MEDIUM",
                [r["url"] for r in sitemap if r.get("last_job_id") == job_id and r.get("http_status") == 200
                 and not inlinks.get(r["url"]) and _path(r["url"]) != "/"],
                "Link to these pages from related pages or navigation; orphans are crawled and ranked poorly."),
        finding("js_only_content", "Pages whose content appears only after JavaScript runs", "HIGH",
                [r["url"] for r in indexable if r.get("render_mode") == "rendered"
                 and (r.get("word_count") or 0) >= 150 and (r.get("raw_word_count") or 0) < 0.3 * (r.get("word_count") or 0)],
                "Server-render or pre-render the main content. AI crawlers (GPTBot, ClaudeBot, PerplexityBot) do not run "
                "JavaScript, so they see these pages as empty, and Google indexes them only after a delayed render."),
        finding("render_failed", "JavaScript pages that did not render", "MEDIUM",
                [r["url"] for r in crawled if r.get("render_mode") == "render_failed"],
                "These pages returned an empty HTML shell and failed to render in a browser; check for script errors or "
                "blocked resources. Their facts above come from the empty shell."),
        finding("broken_pages", "Crawled URLs returning 4xx/5xx", "HIGH",
                [r["url"] for r in crawled if r["http_status"] >= 400],
                "Fix the page, or 301 it to its closest live equivalent and update the links to it."),
    ]
    found = [f for f in out if f]
    sev = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    found.sort(key=lambda f: (-(f["clicks_at_stake"] or 0), sev[f["severity"]], -f["affected"]))
    return {
        "pages_crawled": len(crawled),
        "pages_rendered": sum(1 for r in crawled if r.get("render_mode") == "rendered"),
        "pages_render_failed": sum(1 for r in crawled if r.get("render_mode") == "render_failed"),
        "indexable_pages": len(indexable),
        "sitemap_urls": len(sitemap),
        "ranking_basis": "Search Console clicks on the affected pages, then severity" if demand
        else "severity and pages affected (connect Search Console to rank by traffic at stake)",
        "findings": found,
    }


def _group(rows: List[Dict[str, Any]], field: str) -> Dict[str, List[str]]:
    groups: Dict[str, List[str]] = defaultdict(list)
    for r in rows:
        groups[r.get(field) or ""].append(r["url"])
    return groups


def changes(db: sqlite3.Connection, org_id: str, origin: str, since: str) -> Dict[str, Any]:
    """Pages first seen or changed since ``since`` (ISO time), for incremental re-analysis."""
    new = [r["url"] for r in db.execute("SELECT url FROM site_pages WHERE org_id=? AND origin=? AND first_seen>=?",
                                        (org_id, origin, since))]
    changed = [r["url"] for r in db.execute(
        "SELECT url FROM site_pages WHERE org_id=? AND origin=? AND last_changed>=? AND first_seen<?",
        (org_id, origin, since, since))]
    return {"since": since, "new": new, "changed": changed}


# ---------------------------------------------------------------------------
# Audit sample: which pages the in-depth audit should read
# ---------------------------------------------------------------------------

def audit_sample(db: sqlite3.Connection, org_id: str, origin: str, job_id: str, budget: int,
                 page_demand: Optional[Dict[str, Dict[str, float]]] = None,
                 since: Optional[str] = None) -> List[Dict[str, Any]]:
    """The pages most worth an in-depth audit, chosen from every page the deep crawl reached.

    Four lists are interleaved so a small budget still covers each reason:
      traffic   the pages with the most Search Console clicks (where a fix pays most);
      changed   pages new or changed since the last audit (where regressions appear);
      defect    the worst-traffic example of each site-wide defect (so the fix queue gets a real page);
      sitemap   pages the site itself lists, most recently modified first (coverage when there is no data).
    Only indexable-looking HTML pages that answered 200 are chosen.
    """
    rows = [dict(r) for r in db.execute(
        "SELECT url, http_status, content_type, noindex, last_changed, first_seen, in_sitemap, sitemap_lastmod "
        "FROM site_pages WHERE org_id=? AND origin=? AND last_job_id=?", (org_id, origin, job_id)).fetchall()]
    ok = {r["url"]: r for r in rows if r["http_status"] == 200 and "html" in (r.get("content_type") or "html")}
    if not ok or budget <= 0:
        return []

    demand: Dict[str, float] = {}
    for u, m in (page_demand or {}).items():
        demand[_path(u)] = demand.get(_path(u), 0.0) + float(m.get("clicks") or 0.0) + 0.01 * float(m.get("impressions") or 0.0)
    by_traffic = sorted((u for u in ok if demand.get(_path(u), 0.0) > 0), key=lambda u: -demand.get(_path(u), 0.0))
    changed = sorted((u for u, r in ok.items() if since and ((r.get("last_changed") or "") >= since or (r.get("first_seen") or "") >= since)),
                     key=lambda u: -demand.get(_path(u), 0.0))
    defects: List[str] = []
    severity = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    for f in sorted(site_findings(db, org_id, origin, job_id, page_demand).get("findings", []),
                    key=lambda f: (severity.get(f.get("severity"), 3), -(f.get("clicks_at_stake") or 0))):
        for u in f.get("examples") or []:
            if u in ok:
                defects.append(u)
                break
    sitemap = sorted((u for u, r in ok.items() if r.get("in_sitemap") and not r.get("noindex")),
                     key=lambda u: ok[u].get("sitemap_lastmod") or "", reverse=True)

    lanes = [("traffic", by_traffic), ("changed", changed), ("defect", defects), ("sitemap", sitemap)]
    picked: Dict[str, List[str]] = {}
    order: List[str] = []
    i = 0
    while len(order) < budget and any(i < len(lane) for _, lane in lanes):
        for name, lane in lanes:
            if i < len(lane) and len(order) < budget:
                url = lane[i]
                if url not in picked:
                    order.append(url)
                picked.setdefault(url, []).append(name)
        i += 1
    # A URL picked for one reason can also qualify for others; report all of them.
    for name, lane in lanes:
        for url in lane:
            if url in picked and name not in picked[url]:
                picked[url].append(name)
    return [{"url": u, "reasons": picked[u], "search_demand": round(demand.get(_path(u), 0.0), 1)} for u in order]
