"""Secure ingestion: authenticate, de-duplicate, rate-limit, parse, verify, classify and store one delivery.

Authentication per provider (credentials are never logged or stored in clear):

* Every source has an ingestion token (only its SHA-256 is stored). It is sent as ``Authorization: Bearer <token>`` or
  ``X-Dristik-Token`` (Cloudflare Logpush and Fastly custom headers), or as the Firehose access key
  (``X-Amz-Firehose-Access-Key``) for CloudFront real-time logs.
* Vercel: ``x-vercel-signature`` is checked as HMAC-SHA1 of the raw body with the drain's secret (stored encrypted).
* Generic sources may sign: ``X-Dristik-Timestamp``, ``X-Dristik-Nonce`` and ``X-Dristik-Signature`` =
  hex HMAC-SHA256(signing secret, "<timestamp>.<nonce>." + body). Timestamps outside ±5 minutes and reused nonces are
  rejected (replay protection). Sources can require signing.

Replay and duplicates: a delivery whose provider delivery id (Firehose request id) or body hash was already accepted in
the last 7 days is acknowledged as a duplicate and not processed again; individual events are unique per source event
(provider request id, else a hash of the request), so overlapping deliveries never double count.
"""
from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import hmac
import io
import json
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from app.crawler_telemetry import parsers, registry, store

MAX_BODY = 50 * 1024 * 1024
MAX_DECOMPRESSED = 400 * 1024 * 1024
MAX_LINES = 2_000_000
SIGNATURE_WINDOW_S = 300
REPLAY_WINDOW = timedelta(days=7)
MAX_ERRORS_KEPT = 25
RAW_ROOT = Path(__file__).resolve().parents[2] / "data" / "crawler_telemetry" / "raw"


class IngestError(Exception):
    def __init__(self, status: int, message: str, retry_after: Optional[int] = None):
        super().__init__(message)
        self.status, self.message, self.retry_after = status, message, retry_after


# ------------------------------------------------------------------------------ authentication
def _hdr(h: Mapping[str, str], name: str) -> Optional[str]:
    for k, v in h.items():
        if k.lower() == name.lower():
            return v
    return None


def _secret(src: Dict[str, Any]) -> Optional[str]:
    if not src.get("secret_enc"):
        return None
    from app.connectors.crypto_keyring import decrypt

    return decrypt(src["secret_enc"])


def authenticate(src: Dict[str, Any], body: bytes, headers: Mapping[str, str]) -> str:
    """Return the authentication method used, or raise IngestError(401)."""
    if src.get("status") != "active":
        raise IngestError(403, "This source is paused.")
    cfg = src.get("config") or {}

    def token_ok(t: Optional[str]) -> bool:
        return bool(t) and hmac.compare_digest(store.token_hash(t.strip()), src["token_hash"])

    if src["provider"] == "vercel" and _hdr(headers, "x-vercel-signature") is not None:
        sec = _secret(src)
        expect = hmac.new((sec or "").encode(), body, hashlib.sha1).hexdigest()
        if sec and hmac.compare_digest(expect, _hdr(headers, "x-vercel-signature") or ""):
            return "vercel_signature"
        raise IngestError(401, "Invalid x-vercel-signature.")
    if _hdr(headers, "x-dristik-signature") is not None:
        sec = _secret(src)
        ts, nonce, sig = _hdr(headers, "x-dristik-timestamp"), _hdr(headers, "x-dristik-nonce"), _hdr(headers, "x-dristik-signature")
        if not sec or not ts or not nonce:
            raise IngestError(401, "Signed requests need X-Dristik-Timestamp, X-Dristik-Nonce and a source with a signing secret.")
        try:
            skew = abs(time.time() - int(ts))
        except ValueError:
            raise IngestError(401, "X-Dristik-Timestamp must be Unix seconds.")
        if skew > SIGNATURE_WINDOW_S:
            raise IngestError(401, "Signature timestamp is outside the 5-minute window (replay protection).")
        expect = hmac.new(sec.encode(), f"{ts}.{nonce}.".encode() + body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expect, sig or ""):
            raise IngestError(401, "Invalid X-Dristik-Signature.")
        if not store.use_nonce(src["source_id"], nonce):
            raise IngestError(409, "This nonce was already used (replayed request).")
        return "hmac_sha256"
    if cfg.get("require_signature") or (src["provider"] == "vercel" and src.get("secret_enc")):
        raise IngestError(401, "This source requires signed requests.")
    auth = _hdr(headers, "authorization") or ""
    tok = auth[7:] if auth.lower().startswith("bearer ") else None
    for cand, how in ((tok, "bearer_token"), (_hdr(headers, "x-dristik-token"), "header_token"),
                      (_hdr(headers, "x-amz-firehose-access-key"), "firehose_access_key")):
        if token_ok(cand):
            return how
    raise IngestError(401, "Missing or invalid ingestion credentials.")


def rate_limit(src: Dict[str, Any], st: Dict[str, Any]) -> None:
    minute = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    n = store.hit_rate(src["source_id"], minute)
    if n > int(st.get("rate_limit_per_minute") or 600):
        raise IngestError(429, "Rate limit exceeded for this source.", retry_after=60 - datetime.now(timezone.utc).second)


# ------------------------------------------------------------------------------ decoding
def decode(provider: str, body: bytes, headers: Mapping[str, str]) -> Tuple[List[str], Optional[str]]:
    """Body → (lines, delivery id). Handles gzip and the Firehose HTTP envelope."""
    if len(body) > MAX_BODY:
        raise IngestError(413, f"Payload over {MAX_BODY // (1024 * 1024)} MB.")
    raw = body
    if raw[:2] == b"\x1f\x8b" or (_hdr(headers, "content-encoding") or "").lower() == "gzip":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as g:
                raw = g.read(MAX_DECOMPRESSED + 1)
        except (OSError, EOFError):
            raise IngestError(400, "Body is not valid gzip.")
        if len(raw) > MAX_DECOMPRESSED:
            raise IngestError(413, "Decompressed payload is too large.")
    text = raw.decode("utf-8", errors="replace")
    delivery = None
    if provider == "cloudfront_realtime":
        try:
            env = json.loads(text)
            records = env["records"]
            delivery = env.get("requestId") or _hdr(headers, "x-amz-firehose-request-id")
        except (ValueError, KeyError, TypeError):
            raise IngestError(400, "Expected a Kinesis Firehose HTTP endpoint delivery (JSON with records).")
        lines: List[str] = []
        for r in records:
            try:
                lines.extend(base64.b64decode(r.get("data") or "").decode("utf-8", errors="replace").splitlines())
            except (ValueError, TypeError):
                lines.append("\x00undecodable firehose record")
        return lines[:MAX_LINES], delivery
    return parsers.to_lines(provider, text)[:MAX_LINES], delivery


# ------------------------------------------------------------------------------ helpers
def url_key(host: Optional[str], path: str) -> str:
    h = (host or "").lower().removeprefix("www.")
    p = path or "/"
    if len(p) > 1:
        p = p.rstrip("/")
    return f"{h}{p}"


def _hosts(project: Dict[str, Any]) -> Set[str]:
    from app.agent_pages.service import own_hosts

    return {h.lower().removeprefix("www.") for h in own_hosts(project)}


def host_allowed(host: Optional[str], hosts: Set[str]) -> bool:
    if not host:
        return True
    h = host.lower().removeprefix("www.")
    return any(h == x or h.endswith("." + x) for x in hosts)


def product_keys(org: str, pid: str) -> Set[str]:
    out: Set[str] = set()
    try:
        from urllib.parse import urlsplit

        from app.shopping import store as shp

        for p in shp.products(org, pid):
            if p.get("url"):
                u = urlsplit(p["url"])
                out.add(url_key(u.hostname, u.path))
    except Exception:  # noqa: BLE001 - no catalogue: product pages are recognised by URL pattern only
        pass
    return out


def _dedupe(provider: str, e: Dict[str, Any]) -> str:
    if e.get("request_id"):
        return f"{provider}:{e['request_id']}"
    k = "|".join(str(e.get(x) or "") for x in ("ts", "ip", "method", "host", "path", "query", "status", "bytes", "ua"))
    return "h:" + hashlib.sha256(k.encode("utf-8", "replace")).hexdigest()


def _write_raw(org: str, pid: str, bid: str, lines: List[str]) -> Optional[str]:
    try:
        d = RAW_ROOT / org / pid
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{bid}.log.gz"
        with gzip.open(p, "wt", encoding="utf-8") as f:
            for ln in lines:
                f.write(ln.replace("\n", " ") + "\n")
        return str(p)
    except OSError:
        return None


def raw_line(path: Optional[str], line_no: int) -> Optional[str]:
    if not path or not Path(path).is_file():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for n, ln in enumerate(f, 1):
            if n == line_no:
                return ln.rstrip("\n")
    return None


# ------------------------------------------------------------------------------ pipeline
def _prepare(src: Dict[str, Any], project: Dict[str, Any], lines: List[str]) -> Dict[str, Any]:
    hosts = _hosts(project)
    default_host = project.get("primary_domain")
    cfg = {**(src.get("config") or {}), "default_host": default_host}
    events, errors = [], []
    human_by_day: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    counts = {"parsed": 0, "rejected": 0, "foreign_host": 0, "human": 0}
    for n, e, err in parsers.parse(src["provider"], lines, cfg):
        if err:
            counts["rejected"] += 1
            if len(errors) < MAX_ERRORS_KEPT:
                errors.append({"line": n, "error": err, "sample": (lines[n - 1] if 0 < n <= len(lines) else "")[:300]})
            continue
        counts["parsed"] += 1
        if not host_allowed(e["host"], hosts):
            counts["foreign_host"] += 1
            if len(errors) < MAX_ERRORS_KEPT:
                errors.append({"line": n, "error": f"host {e['host']} is not one of this project's domains"})
            continue
        e["host"] = e["host"] or default_host
        e["line_no"] = n
        day = e["ts"].date().isoformat()
        human_by_day[day][1] += e["bytes"] or 0
        if registry.is_automation(e["ua"]) or e.get("signature_agent"):
            events.append(e)
        else:
            counts["human"] += 1
            human_by_day[day][0] += 1
    return {"events": events, "errors": errors, "counts": counts, "human_by_day": dict(human_by_day)}


def _persist(src: Dict[str, Any], bid: str, prep: Dict[str, Any], verified: Dict[Tuple[str, Optional[str]], Dict[str, Any]],
             pkeys: Set[str]) -> Dict[str, int]:
    org, pid, provider = src["org_id"], src["project_id"], src["provider"]
    rows = []
    auto_by_day: Dict[str, int] = defaultdict(int)
    for e in prep["events"]:
        uk = url_key(e["host"], e["path"])
        c = registry.identify(e["ua"])
        ver = verified.get((c["token"], e["ip"])) if c else None
        cls = registry.classify(e["ua"], e["path"], ver, product_keys=pkeys, url_key=uk,
                                cdn_bot_category=e.get("cdn_bot_category"), signature_agent=e.get("signature_agent"))
        ts = e["ts"].astimezone(timezone.utc)
        day = ts.date().isoformat()
        rows.append({
            "event_id": store.new_id("cte"), "org_id": org, "project_id": pid, "source_id": src["source_id"], "batch_id": bid,
            "line_no": e["line_no"], "dedupe_key": _dedupe(provider, {**e, "ts": ts.isoformat()}), "provider": provider,
            "ts": ts.isoformat(), "day": day, "host": e["host"], "method": (e["method"] or "GET")[:10], "path": (e["path"] or "/")[:2000],
            "query": (e["query"] or "")[:1000], "url_key": uk[:2100], "status": e["status"], "bytes": e["bytes"], "latency_ms": e["latency_ms"],
            "cache": e["cache"], "waf": None if e["waf"] is None else int(bool(e["waf"])), "ip": e["ip"], "ua": (e["ua"] or "")[:600],
            "bot": cls["bot"], "operator": cls["operator"], "ai": int(bool(cls["ai"])), "intent": cls["intent"],
            "confidence": cls["confidence"], "evidence_json": json.dumps(cls["evidence"]), "verification": cls["verification"],
            "verification_method": (ver or {}).get("method"), "verification_detail": (ver or {}).get("detail"),
            "request_id": e.get("request_id"), "edge": e.get("edge"), "is_product": int(uk in pkeys or bool(registry.PRODUCT_PATH.search(e["path"] or "")))})
    with store.connect() as conn:
        inserted = store.insert_events(conn, rows) if rows else []
        stored = len(inserted)
        for r in inserted:  # duplicates do not count twice in the daily totals
            auto_by_day[r["day"]] += 1
        for day, (human, nbytes) in prep["human_by_day"].items():
            store.add_daily(conn, org, pid, day, human + auto_by_day.get(day, 0), auto_by_day.get(day, 0), nbytes)
        for day, n in auto_by_day.items():
            if day not in prep["human_by_day"]:
                store.add_daily(conn, org, pid, day, n, n, 0)
    tss = sorted(r["ts"] for r in rows)
    return {"automation": len(rows), "stored": stored, "duplicates": len(rows) - stored,
            "first": tss[0] if tss else None, "last": tss[-1] if tss else None}


async def ingest(src: Dict[str, Any], body: bytes, headers: Mapping[str, str], *, auth_method: str,
                 remote_ip: Optional[str] = None, lines: Optional[List[str]] = None) -> Dict[str, Any]:
    """Process one delivery or upload for a source whose credentials were already checked."""
    from app.workspace.store import get_registry

    t0 = time.time()
    org, pid = src["org_id"], src["project_id"]
    st = store.settings(org, pid)
    sha = hashlib.sha256(body).hexdigest()
    if lines is None:
        lines, delivery = await asyncio.to_thread(decode, src["provider"], body, headers)
    else:
        delivery = None
    since = (datetime.now(timezone.utc) - REPLAY_WINDOW).isoformat()
    prev = (store.seen_delivery(src["source_id"], delivery) if delivery else None) or store.seen_body(src["source_id"], sha, since)
    bid = store.new_id("ctb")
    base = {"batch_id": bid, "org_id": org, "project_id": pid, "source_id": src["source_id"], "provider": src["provider"],
            "received_at": store.now(), "auth_method": auth_method, "body_sha256": sha, "delivery_id": delivery, "bytes": len(body),
            "lines": len(lines)}
    if prev:
        store.insert_batch({**base, "status": "duplicate", "detail": f"Same delivery as {prev['batch_id']}; not processed again.",
                            "duration_ms": int((time.time() - t0) * 1000)})
        store.update_source(org, pid, src["source_id"], last_received_at=store.now(), last_status="duplicate")
        return {"batch_id": bid, "status": "duplicate", "duplicate_of": prev["batch_id"], "stored": 0}
    day = datetime.now(timezone.utc).date().isoformat()
    if store.events_today(org, pid, day) >= int(st.get("max_events_per_day") or 5_000_000):
        store.insert_batch({**base, "status": "rejected", "detail": "Daily event quota reached.", "duration_ms": 0})
        raise IngestError(429, "Daily event quota for this project is reached.", retry_after=3600)
    try:
        project = get_registry().get_project(org, pid)
    except Exception:  # noqa: BLE001
        raise IngestError(404, "The project for this source no longer exists.")
    prep = await asyncio.to_thread(_prepare, src, project, lines)
    pairs = {(c["token"], e["ip"]) for e in prep["events"] if (c := registry.identify(e["ua"]))}
    verified = await registry.verify_many(pairs, st.get("custom_ranges") or {})
    pkeys = await asyncio.to_thread(product_keys, org, pid)
    res = await asyncio.to_thread(_persist, src, bid, prep, verified, pkeys)
    c = prep["counts"]
    status = "rejected" if c["parsed"] == 0 and c["rejected"] else ("partial" if c["rejected"] or c["foreign_host"] else "accepted")
    raw_path = (await asyncio.to_thread(_write_raw, org, pid, bid, lines)) if lines else None
    expires = (datetime.now(timezone.utc) + timedelta(days=int(st.get("raw_retention_days") or 14))).isoformat()
    store.insert_batch({**base, "status": status, "parsed": c["parsed"], "automation": res["automation"], "stored": res["stored"],
                        "duplicates": res["duplicates"], "human": c["human"], "rejected": c["rejected"], "foreign_host": c["foreign_host"],
                        "errors": prep["errors"], "first_event_at": res["first"], "last_event_at": res["last"], "raw_path": raw_path,
                        "raw_expires_at": expires if raw_path else None, "duration_ms": int((time.time() - t0) * 1000),
                        "detail": f"from {remote_ip}" if remote_ip else None})
    store.update_source(org, pid, src["source_id"], last_received_at=store.now(), last_status=status,
                        last_error=(prep["errors"][0]["error"] if prep["errors"] else None))
    try:
        from app.crawler_telemetry import alerts

        await asyncio.to_thread(alerts.evaluate_throttled, org, pid)
    except Exception:  # noqa: BLE001 - alerts never fail an ingestion
        pass
    return {"batch_id": bid, "status": status, "lines": len(lines), "parsed": c["parsed"], "stored": res["stored"],
            "duplicates": res["duplicates"], "human": c["human"], "rejected": c["rejected"], "foreign_host": c["foreign_host"],
            "errors": prep["errors"][:5]}
