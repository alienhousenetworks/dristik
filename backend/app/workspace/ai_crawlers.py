"""AI crawler activity from uploaded server or CDN access logs.

AI crawlers do not run JavaScript, so the browser snippet never sees them; access logs are the
only first-party record. Each upload is parsed once and only an aggregate is stored (no IPs, no
raw lines). Bot identity is taken from the user agent, which can be spoofed: results are labelled
``user_agent_claimed`` and requests from IPs that sent several bot names are reported.

Supported: Combined/Common Log Format (Nginx, Apache) and JSON-lines logs with common field names
(Cloudflare Logpush, CloudFront converted to JSON). Lines in other formats are counted as unparsed,
never guessed.
"""
from __future__ import annotations
from app.db.compat import connect as db_connect

import gzip
import hashlib
import io
import json
import re
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_DECOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_LINES = 2_000_000

# (bot, operator, purpose) — purpose: training | search | user_fetch
AI_BOTS: List[Tuple[str, str, str, re.Pattern]] = [
    ("GPTBot", "OpenAI", "training", re.compile(r"\bGPTBot\b", re.I)),
    ("OAI-SearchBot", "OpenAI", "search", re.compile(r"\bOAI-SearchBot\b", re.I)),
    ("ChatGPT-User", "OpenAI", "user_fetch", re.compile(r"\bChatGPT-User\b", re.I)),
    ("ClaudeBot", "Anthropic", "training", re.compile(r"\bClaudeBot\b", re.I)),
    ("Claude-SearchBot", "Anthropic", "search", re.compile(r"\bClaude-SearchBot\b", re.I)),
    ("Claude-User", "Anthropic", "user_fetch", re.compile(r"\bClaude-User\b|\bClaude-Web\b", re.I)),
    ("PerplexityBot", "Perplexity", "search", re.compile(r"\bPerplexityBot\b", re.I)),
    ("Perplexity-User", "Perplexity", "user_fetch", re.compile(r"\bPerplexity-User\b", re.I)),
    ("Google-Extended", "Google", "training", re.compile(r"\bGoogle-Extended\b", re.I)),
    ("Googlebot", "Google", "search", re.compile(r"\bGooglebot\b", re.I)),
    ("Bingbot", "Microsoft", "search", re.compile(r"\bbingbot\b", re.I)),
    ("Applebot-Extended", "Apple", "training", re.compile(r"\bApplebot-Extended\b", re.I)),
    ("Applebot", "Apple", "search", re.compile(r"\bApplebot\b", re.I)),
    ("Meta-ExternalAgent", "Meta", "training", re.compile(r"\bmeta-externalagent\b", re.I)),
    ("Meta-ExternalFetcher", "Meta", "user_fetch", re.compile(r"\bmeta-externalfetcher\b", re.I)),
    ("Amazonbot", "Amazon", "search", re.compile(r"\bAmazonbot\b", re.I)),
    ("Bytespider", "ByteDance", "training", re.compile(r"\bBytespider\b", re.I)),
    ("CCBot", "Common Crawl", "training", re.compile(r"\bCCBot\b", re.I)),
    ("DuckAssistBot", "DuckDuckGo", "user_fetch", re.compile(r"\bDuckAssistBot\b", re.I)),
    ("MistralAI-User", "Mistral", "user_fetch", re.compile(r"\bMistralAI-User\b", re.I)),
    ("cohere-ai", "Cohere", "training", re.compile(r"\bcohere-ai\b", re.I)),
]
CLF = re.compile(r'^(?P<ip>\S+)\s+\S+\s+\S+\s+\[(?P<time>[^\]]+)\]\s+"(?P<method>[A-Z]+)\s+(?P<path>\S+)[^"]*"\s+'
                 r'(?P<status>\d{3})\s+(?P<bytes>\S+)(?:\s+"(?P<referer>[^"]*)")?(?:\s+"(?P<agent>[^"]*)")?')
JSON_FIELDS = {
    "agent": ("ClientRequestUserAgent", "user_agent", "userAgent", "http_user_agent", "cs(User-Agent)"),
    "path": ("ClientRequestPath", "ClientRequestURI", "path", "uri", "request_uri", "cs-uri-stem"),
    "status": ("EdgeResponseStatus", "OriginResponseStatus", "status", "status_code", "sc-status"),
    "time": ("EdgeStartTimestamp", "timestamp", "time", "@timestamp", "date"),
    "ip": ("ClientIP", "ip", "client_ip", "remote_addr", "c-ip"),
}


class LogRejected(ValueError):
    pass


def read_upload(raw: bytes) -> str:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise LogRejected(f"Upload is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    if raw[:2] == b"\x1f\x8b":
        out = io.BytesIO()
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            while True:
                chunk = gz.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                if out.tell() > MAX_DECOMPRESSED_BYTES:
                    raise LogRejected("Decompressed log is too large.")
        raw = out.getvalue()
    return raw.decode("utf-8", errors="replace")


def _identify(agent: str) -> Optional[Tuple[str, str, str]]:
    for name, operator, purpose, pattern in AI_BOTS:
        if pattern.search(agent):
            return name, operator, purpose
    return None


def _parse_time(value: Any) -> Optional[datetime]:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        n = float(value)
        n = n / 1e9 if n > 1e14 else (n / 1e3 if n > 1e11 else n)  # ns / ms / s
        return datetime.fromtimestamp(n, tz=timezone.utc)
    text = str(value)
    for fmt in ("%d/%b/%Y:%H:%M:%S %z",):
        try:
            return datetime.strptime(text, fmt).astimezone(timezone.utc)
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _records(text: str) -> Iterable[Optional[Dict[str, Any]]]:
    for n, line in enumerate(text.splitlines()):
        if n >= MAX_LINES:
            break
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("{"):
            try:
                obj = json.loads(line)
            except ValueError:
                yield None
                continue
            rec = {k: next((obj[f] for f in fields if f in obj), None) for k, fields in JSON_FIELDS.items()}
            yield rec if rec["agent"] is not None else None
            continue
        m = CLF.match(line)
        yield ({"agent": m.group("agent") or "", "path": m.group("path"), "status": m.group("status"),
                "time": m.group("time"), "ip": m.group("ip")} if m else None)


def analyze(text: str) -> Dict[str, Any]:
    parsed = unparsed = 0
    bots: Dict[str, Dict[str, Any]] = {}
    daily: Dict[str, Counter] = defaultdict(Counter)
    paths: Dict[str, Counter] = defaultdict(Counter)
    status: Dict[str, Counter] = defaultdict(Counter)
    ip_bots: Dict[str, set] = defaultdict(set)
    first: Optional[datetime] = None
    last: Optional[datetime] = None
    for rec in _records(text):
        if rec is None:
            unparsed += 1
            continue
        parsed += 1
        ts = _parse_time(rec.get("time"))
        if ts:
            first = ts if first is None or ts < first else first
            last = ts if last is None or ts > last else last
        hit = _identify(str(rec.get("agent") or ""))
        if not hit:
            continue
        name, operator, purpose = hit
        entry = bots.setdefault(name, {"bot": name, "operator": operator, "purpose": purpose, "requests": 0,
                                       "errors": 0, "blocked": 0})
        entry["requests"] += 1
        try:
            code = int(str(rec.get("status") or "0"))
        except ValueError:
            code = 0
        status[name][str(code)] += 1
        if code in (401, 403, 429):
            entry["blocked"] += 1
        elif code >= 500:
            entry["errors"] += 1
        path = str(rec.get("path") or "/").split("?")[0][:300]
        paths[name][path] += 1
        if ts:
            daily[ts.date().isoformat()][name] += 1
        if rec.get("ip"):
            ip_bots[str(rec["ip"])].add(name)
    total = sum(b["requests"] for b in bots.values())
    for name, entry in bots.items():
        entry["status_codes"] = dict(status[name])
        entry["top_paths"] = [{"path": p, "requests": c} for p, c in paths[name].most_common(10)]
        entry["blocked_pct"] = round(entry["blocked"] / entry["requests"] * 100, 1)
    all_paths: Counter = Counter()
    for c in paths.values():
        all_paths.update(c)
    return {
        "lines_parsed": parsed,
        "lines_unparsed": unparsed,
        "ai_requests": total,
        "first_seen": first.isoformat() if first else None,
        "last_seen": last.isoformat() if last else None,
        "bots": sorted(bots.values(), key=lambda b: -b["requests"]),
        "daily": [{"date": d, **dict(c)} for d, c in sorted(daily.items())],
        "top_paths": [{"path": p, "requests": c} for p, c in all_paths.most_common(25)],
        "suspicious_ips": sum(1 for v in ip_bots.values() if len(v) > 2),
        "identity": "user_agent_claimed",
    }


# ------------------------------------------------------------------------------ storage
_SCHEMA = """
CREATE TABLE IF NOT EXISTS project_crawler_logs (
    upload_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    uploaded_by TEXT,
    uploaded_at TEXT NOT NULL,
    UNIQUE (org_id, project_id, content_sha256)
);
"""


def _conn():
    import sqlite3

    from app.workspace.db_schema import ensure_schema
    from app.workspace.store import get_registry

    path = get_registry().db_path
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    ensure_schema(conn, path, "ai_crawlers", _SCHEMA)
    return conn


def store_upload(org: str, pid: str, filename: str, raw: bytes, actor: Optional[str]) -> Dict[str, Any]:
    digest = hashlib.sha256(raw).hexdigest()
    conn = _conn()
    try:
        dup = conn.execute("SELECT upload_id FROM project_crawler_logs WHERE org_id = ? AND project_id = ? "
                           "AND content_sha256 = ?", (org, pid, digest)).fetchone()
        if dup:
            return {**get_upload(org, pid, dup["upload_id"]), "duplicate": True}
        summary = analyze(read_upload(raw))
        if summary["lines_parsed"] == 0:
            raise LogRejected("No line could be read as an access log (Combined Log Format or JSON lines).")
        upload_id = "clog_" + uuid.uuid4().hex[:16]
        conn.execute("INSERT INTO project_crawler_logs (upload_id, org_id, project_id, filename, content_sha256, "
                     "summary_json, uploaded_by, uploaded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (upload_id, org, pid, (filename or "log")[:200], digest, json.dumps(summary), actor,
                      datetime.now(timezone.utc).isoformat()))
        conn.commit()
    finally:
        conn.close()
    return {**get_upload(org, pid, upload_id), "duplicate": False}


def get_upload(org: str, pid: str, upload_id: str) -> Optional[Dict[str, Any]]:
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM project_crawler_logs WHERE org_id = ? AND project_id = ? AND upload_id = ?",
                           (org, pid, upload_id)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {"upload_id": row["upload_id"], "filename": row["filename"], "uploaded_at": row["uploaded_at"],
            "uploaded_by": row["uploaded_by"], "summary": json.loads(row["summary_json"])}


def list_uploads(org: str, pid: str, limit: int = 50) -> List[Dict[str, Any]]:
    conn = _conn()
    try:
        rows = conn.execute("SELECT upload_id FROM project_crawler_logs WHERE org_id = ? AND project_id = ? "
                            "ORDER BY uploaded_at DESC LIMIT ?", (org, pid, limit)).fetchall()
    finally:
        conn.close()
    return [u for u in (get_upload(org, pid, r["upload_id"]) for r in rows) if u]


def delete_upload(org: str, pid: str, upload_id: str) -> bool:
    conn = _conn()
    try:
        cur = conn.execute("DELETE FROM project_crawler_logs WHERE org_id = ? AND project_id = ? AND upload_id = ?",
                           (org, pid, upload_id))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()
