"""YouTube video SEO: keyword results, channel position and per-video optimisation checks.

* Keyword results — DataForSEO ``serp/youtube/organic`` (a live fetch of YouTube search, OBSERVED).
* Video details — DataForSEO ``serp/youtube/video_info`` (counts are what YouTube shows publicly).

Video checks are deterministic rules; each names its threshold. Nothing is inferred about the
YouTube ranking algorithm beyond what the rule states.
"""
from __future__ import annotations

import re
import sqlite3
from app.db.compat import connect as db_connect
from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from app.research import client

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
TIMESTAMP = re.compile(r"(?m)^\s*\(?(\d{1,2}:)?\d{1,2}:\d{2}\)?\s+\S")


def video_id(raw: str) -> str:
    raw = (raw or "").strip()
    if VIDEO_ID.match(raw):
        return raw
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})", raw)
    if not m or not re.match(r"^https?://([a-z0-9-]+\.)?(youtube\.com|youtu\.be)/", raw):
        raise ValueError("Enter a YouTube video URL or an 11-character video ID.")
    return m.group(1)


def _num(v: Any) -> Optional[int]:
    return int(v) if isinstance(v, (int, float)) else None


# ------------------------------------------------------------------ channel setting
def _db():
    from app.workspace.store import get_registry

    conn = db_connect(get_registry().db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS project_youtube_channel (
        org_id TEXT NOT NULL, project_id TEXT NOT NULL, channel TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY (org_id, project_id))""")
    return conn


def get_channel(org_id: str, project_id: str) -> Optional[str]:
    conn = _db()
    try:
        row = conn.execute("SELECT channel FROM project_youtube_channel WHERE org_id = ? AND project_id = ?",
                           (org_id, project_id)).fetchone()
    finally:
        conn.close()
    return row["channel"] if row else None


def set_channel(org_id: str, project_id: str, channel: Optional[str]) -> Optional[str]:
    value = (channel or "").strip()
    if value:
        m = re.search(r"youtube\.com/(@[\w.-]+|channel/(UC[\w-]{22})|c/[\w.-]+|user/[\w.-]+)", value)
        if m:
            value = m.group(2) or m.group(1)
        if not re.fullmatch(r"@[\w.-]{2,100}|UC[\w-]{22}|(c|user)/[\w.-]{1,100}|[\w .&'-]{2,100}", value):
            raise ValueError("Enter a channel URL, @handle, channel ID (UC…) or channel name.")
    conn = _db()
    try:
        with conn:
            if value:
                conn.execute("INSERT INTO project_youtube_channel VALUES (?, ?, ?, ?) ON CONFLICT(org_id, project_id) "
                             "DO UPDATE SET channel = excluded.channel, updated_at = excluded.updated_at",
                             (org_id, project_id, value, datetime.now(timezone.utc).isoformat()))
            else:
                conn.execute("DELETE FROM project_youtube_channel WHERE org_id = ? AND project_id = ?", (org_id, project_id))
    finally:
        conn.close()
    return value or None


def _is_channel(item: Dict[str, Any], channel: Optional[str]) -> bool:
    if not channel:
        return False
    c = channel.lower()
    fields = [str(item.get(k) or "").lower() for k in ("channel_id", "channel_url", "channel_name", "channel_handle")]
    if c.startswith("uc"):
        return c == fields[0] or c in fields[1]
    if c.startswith("@"):
        return c in fields[1] or c == fields[3]
    return c == fields[2] or c in fields[1]


# ------------------------------------------------------------------ keyword results
def keyword_results(org_id: str, keyword: str, market: Dict[str, Any], channel: Optional[str], *,
                    refresh: bool = False) -> Dict[str, Any]:
    from app.research.keywords import clean_keyword

    kw = clean_keyword(keyword)
    res = client.call(org_id, "/v3/serp/youtube/organic/live/advanced",
                      [{"keyword": kw, "location_code": market["location_code"], "language_code": market["language_code"],
                        "device": "desktop", "block_depth": 20}], refresh=refresh)
    meta = {"status": "OBSERVED" if res["status"] == "ESTIMATED" else res["status"], "reason": res.get("reason"),
            "action": res.get("action"), "fetched_at": res.get("fetched_at"), "cached": res.get("cached", False)}
    videos = []
    for i in client.first_items(res):
        if i.get("type") != "youtube_video":  # paid placements are excluded from organic results
            continue
        videos.append({
            "position": i.get("rank_group"), "video_id": i.get("video_id"), "title": i.get("title"), "url": i.get("url"),
            "channel_name": i.get("channel_name"), "channel_url": i.get("channel_url"), "views": _num(i.get("views_count")),
            "published": i.get("publication_date") or i.get("timestamp"), "duration": i.get("duration_time"),
            "is_live": bool(i.get("is_live")), "is_short": bool(i.get("is_shorts")),
            "keyword_in_title": kw in str(i.get("title") or "").lower(), "is_you": _is_channel(i, channel),
        })
    views = [v["views"] for v in videos if v["views"] is not None]
    yours = [v for v in videos if v["is_you"]]
    channels: Dict[str, int] = {}
    for v in videos[:10]:
        if v["channel_name"]:
            channels[v["channel_name"]] = channels.get(v["channel_name"], 0) + 1
    return {
        "keyword": kw, "market": market, **meta, "videos": videos,
        "summary": {
            "videos": len(videos), "median_views": int(median(views)) if views else None,
            "top10_keyword_in_title_rate": (round(100 * sum(1 for v in videos[:10] if v["keyword_in_title"]) / len(videos[:10]), 1)
                                            if videos else None),
            "shorts_in_top10": sum(1 for v in videos[:10] if v["is_short"]),
            "your_best_position": min((v["position"] for v in yours if v["position"]), default=None),
            "channel_configured": bool(channel),
            "top_channels": sorted(({"channel": k, "videos_in_top10": n} for k, n in channels.items()),
                                   key=lambda x: -x["videos_in_top10"])[:5],
        },
        "source": "Live YouTube search results via DataForSEO (top 20, desktop)",
    }


# ------------------------------------------------------------------ video audit
def _check(rule: str, ok: Optional[bool], detail: str, weight: int = 1) -> Dict[str, Any]:
    return {"rule": rule, "status": "pass" if ok else ("not_applicable" if ok is None else "fail"), "detail": detail,
            "weight": weight}


def video_audit(org_id: str, raw_video: str, target_keyword: Optional[str] = None, *, refresh: bool = False) -> Dict[str, Any]:
    vid = video_id(raw_video)
    kw = target_keyword.strip().lower() if target_keyword and target_keyword.strip() else None
    res = client.call(org_id, "/v3/serp/youtube/video_info/live/advanced",
                      [{"video_id": vid, "location_code": 2840, "language_code": "en"}], refresh=refresh)
    if res["status"] != "ESTIMATED":
        return {"video_id": vid, "status": res["status"], "reason": res.get("reason"), "action": res.get("action"),
                "video": None, "checks": []}
    info = next((i for i in client.first_items(res) if "video" in str(i.get("type"))), None)
    if not info:
        return {"video_id": vid, "status": "UNAVAILABLE", "reason": "YouTube returned no details for this video.",
                "video": None, "checks": []}
    title = str(info.get("title") or "")
    desc = str(info.get("description") or "")
    tags = [str(t) for t in (info.get("keywords") or info.get("tags") or []) if t]
    hashtags = re.findall(r"#\w+", desc)
    views, likes, comments = _num(info.get("views_count")), _num(info.get("likes_count")), _num(info.get("comments_count"))
    checks = [
        _check("title_length", 30 <= len(title) <= 70, f"Title is {len(title)} characters (aim for 30–70 so it is not truncated).", 2),
        _check("title_keyword", (kw in title.lower()) if kw else None,
               f"Target keyword {'appears' if kw and kw in title.lower() else 'does not appear'} in the title." if kw else "No target keyword given.", 3),
        _check("description_length", len(desc) >= 250, f"Description is {len(desc)} characters (aim for at least 250).", 2),
        _check("description_keyword_early", (kw in desc[:150].lower()) if kw else None,
               "Target keyword in the first 150 characters of the description." if kw else "No target keyword given.", 2),
        _check("chapters", bool(TIMESTAMP.search(desc)), "Description has timestamps, so YouTube can show chapters and key moments.", 2),
        _check("tags", 5 <= len(tags) <= 15 if tags else False, f"{len(tags)} tags (aim for 5–15 relevant tags)."),
        _check("hashtags", len(hashtags) <= 15, f"{len(hashtags)} hashtags (YouTube ignores all hashtags above 15)."),
        _check("links", "http" in desc, "Description links to a destination (site, product or playlist)."),
    ]
    applicable = [c for c in checks if c["status"] != "not_applicable"]
    score = round(100 * sum(c["weight"] for c in applicable if c["status"] == "pass") / sum(c["weight"] for c in applicable)) if applicable else None
    return {
        "video_id": vid, "status": "OBSERVED", "reason": None, "target_keyword": kw,
        "video": {"title": title, "channel_name": info.get("channel_name"), "url": f"https://www.youtube.com/watch?v={vid}",
                  "published": info.get("publication_date"), "duration": info.get("duration_time"), "views": views,
                  "likes": likes, "comments": comments, "tags": tags[:30], "category": info.get("category"),
                  "description_excerpt": desc[:500],
                  "engagement_rate": round(100 * ((likes or 0) + (comments or 0)) / views, 2) if views else None},
        "checks": checks, "score": score,
        "score_method": "Weighted share of applicable checks passed (title keyword ×3; title length, description length, "
                        "early keyword and chapters ×2; others ×1). A checklist score, not a ranking prediction.",
        "source": "YouTube public video details via DataForSEO video_info",
    }


_YT_URL_TS = re.compile(r"[?&](?:t|start)=([0-9hms]+)", re.I)
_YT_HMS = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?$", re.I)


def parse_youtube_seconds(raw: str) -> Optional[int]:
    """Convert YouTube `t=` / `start=` value (e.g. '90', '1m30s', '1h2m3s') into seconds."""
    s = (raw or "").strip().lower()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    m = _YT_HMS.match(s)
    if not m or not any(m.groups()):
        return None
    h, mn, sec = (int(g or 0) for g in m.groups())
    return h * 3600 + mn * 60 + sec


def extract_youtube_citation_timestamps(org_id: str, project_id: str, days: int = 90) -> Dict[str, Any]:
    """Extract cited YouTube videos and any URL/inline timestamps from stored AI Visibility observations."""
    from datetime import datetime, timedelta, timezone
    from app.ai_visibility import store as aiv_store

    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 365)))).isoformat()
    videos: Dict[str, Dict[str, Any]] = {}
    with aiv_store.connect() as conn:
        rows = conn.execute(
            """SELECT c.url, c.canonical_url, c.title, c.engine_key, c.observation_id, c.observed_at, o.raw_content
               FROM ai_visibility_citations c
               LEFT JOIN ai_visibility_observations o ON o.observation_id = c.observation_id
               WHERE c.org_id=? AND c.project_id=? AND c.observed_at>=?
                 AND (LOWER(c.domain) LIKE '%youtube.com%' OR LOWER(c.domain) LIKE '%youtu.be%')""",
            (org_id, project_id, since),
        ).fetchall()

    for r in rows:
        raw_url = r["url"] or r["canonical_url"] or ""
        try:
            vid = video_id(raw_url)
        except ValueError:
            continue
        slot = videos.setdefault(
            vid,
            {
                "video_id": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": r["title"] or "",
                "citations": 0,
                "engines": set(),
                "timestamps_seconds": set(),
                "inline_timestamps": set(),
                "observation_ids": [],
                "last_cited": r["observed_at"],
            },
        )
        slot["citations"] += 1
        if r["engine_key"]:
            slot["engines"].add(r["engine_key"])
        if r["observation_id"] and len(slot["observation_ids"]) < 10:
            slot["observation_ids"].append(r["observation_id"])
        if r["observed_at"] > slot["last_cited"]:
            slot["last_cited"] = r["observed_at"]
        tm = _YT_URL_TS.search(raw_url)
        if tm:
            secs = parse_youtube_seconds(tm.group(1))
            if secs is not None:
                slot["timestamps_seconds"].add(secs)
        body = r["raw_content"] or ""
        if vid in body:
            idx = body.find(vid)
            window = body[max(0, idx - 120): idx + 180]
            for ts in TIMESTAMP.findall(window):
                slot["inline_timestamps"].add(ts)

    out = [
        {
            "video_id": v["video_id"],
            "url": v["url"],
            "title": v["title"],
            "citations": v["citations"],
            "engines": sorted(v["engines"]),
            "timestamps_seconds": sorted(v["timestamps_seconds"]),
            "inline_timestamps": sorted(v["inline_timestamps"]),
            "observation_ids": v["observation_ids"],
            "last_cited": v["last_cited"],
        }
        for v in sorted(videos.values(), key=lambda x: (-x["citations"], x["video_id"]))
    ]
    return {"days": days, "total_videos": len(out), "videos": out}
