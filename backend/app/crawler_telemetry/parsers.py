"""Provider log adapters. Each turns a provider's log lines into one normalised event shape, or a per-line error.

Normalised event: ts (aware datetime), host, method, path, query, status, bytes, ua, ip, latency_ms, cache, waf
(True / False / None when the provider does not report it), request_id, edge, cdn_bot_category, signature_agent.

* ``cloudflare``          – Logpush ``http_requests`` dataset, NDJSON (gzip handled by the caller).
* ``cloudfront``          – CloudFront standard access logs (W3C, tab-separated, ``#Fields`` header), as files.
* ``cloudfront_realtime`` – CloudFront real-time logs delivered through Kinesis Data Firehose (tab-separated records,
                            field order from the source's configuration).
* ``fastly``              – Fastly HTTPS log streaming with Dristik's recommended JSON format.
* ``vercel``              – Vercel Log Drains (JSON array or NDJSON); only request (proxy) entries are events.
* ``generic``             – JSON lines with common field names, or Combined/Common Log Format (Nginx, Apache).

Nothing is guessed: a line that does not parse is reported with its line number.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import unquote, urlsplit

from app.workspace.ai_crawlers import CLF, _parse_time

PROVIDERS = {
    "cloudflare": "Cloudflare Logpush",
    "cloudfront": "AWS CloudFront access logs (S3)",
    "cloudfront_realtime": "AWS CloudFront real-time logs (Kinesis Firehose)",
    "fastly": "Fastly log streaming",
    "vercel": "Vercel Log Drains",
    "akamai": "Akamai DataStream 2 (JSON)",
    "wordpress": "WordPress AI Crawler Plugin / Webhook",
    "generic": "Other: JSON lines or Nginx/Apache combined logs",
}
WAF_REPORTED = {
    "cloudflare": True,
    "vercel": True,
    "fastly": True,
    "akamai": True,
    "cloudfront": False,
    "cloudfront_realtime": False,
    "wordpress": False,
    "generic": False,
}

CLOUDFRONT_DEFAULT_FIELDS = (
    "date time x-edge-location sc-bytes c-ip cs-method cs(Host) cs-uri-stem sc-status cs(Referer) cs(User-Agent) cs-uri-query "
    "cs(Cookie) x-edge-result-type x-edge-request-id x-host-header cs-protocol cs-bytes time-taken x-forwarded-for ssl-protocol "
    "ssl-cipher x-edge-response-result-type cs-protocol-version fle-status fle-encrypted-fields c-port time-to-first-byte "
    "x-edge-detailed-result-type sc-content-type sc-content-len sc-range-start sc-range-end").split()
CLOUDFRONT_REALTIME_FIELDS = ("timestamp c-ip time-to-first-byte sc-status sc-bytes cs-method cs-protocol cs-host cs-uri-stem "
                              "cs-bytes x-edge-location x-edge-request-id x-host-header time-taken cs-protocol-version c-ip-version "
                              "cs-user-agent cs-referer cs-cookie cs-uri-query x-edge-response-result-type x-forwarded-for "
                              "ssl-protocol ssl-cipher x-edge-result-type").split()
FASTLY_FORMAT = (
    '{"timestamp":"%{strftime(\\{"%Y-%m-%dT%H:%M:%S%z"\\}, time.start)}V",'
    '"client_ip":"%{req.http.Fastly-Client-IP}V",'
    '"host":"%{if(req.http.Fastly-Orig-Host, req.http.Fastly-Orig-Host, req.http.Host)}V",'
    '"method":"%{json.escape(req.method)}V","url":"%{json.escape(req.url)}V",'
    '"status":%{resp.status}V,"bytes":%{resp.bytes_written}V,'
    '"user_agent":"%{json.escape(req.http.User-Agent)}V","duration_ms":%{time.elapsed.msec}V,'
    '"cache_status":"%{fastly_info.state}V","request_id":"%{req.xid}V","pop":"%{server.datacenter}V",'
    '"signature_agent":"%{json.escape(req.http.Signature-Agent)}V"}')

Parsed = Tuple[int, Optional[Dict[str, Any]], Optional[str]]


def _int(v: Any) -> Optional[int]:
    try:
        return int(float(v)) if v not in (None, "", "-") else None
    except (TypeError, ValueError):
        return None


def _float(v: Any) -> Optional[float]:
    try:
        return float(v) if v not in (None, "", "-") else None
    except (TypeError, ValueError):
        return None


def _split(uri: Optional[str]) -> Tuple[str, str]:
    u = urlsplit(uri or "/")
    return (u.path or "/"), (u.query or "")


def _ev(**kw: Any) -> Dict[str, Any]:
    base = {"ts": None, "host": None, "method": "GET", "path": "/", "query": "", "status": None, "bytes": None, "ua": "",
            "ip": None, "latency_ms": None, "cache": None, "waf": None, "request_id": None, "edge": None,
            "cdn_bot_category": None, "signature_agent": None}
    base.update({k: v for k, v in kw.items() if v is not None or k == "waf"})
    if base["host"]:
        base["host"] = str(base["host"]).lower().split(":")[0]
    if base["ua"] == "-":
        base["ua"] = ""
    return base


def _need(e: Dict[str, Any]) -> Optional[str]:
    if e["ts"] is None:
        return "missing or unreadable timestamp"
    if e["status"] is None:
        return "missing HTTP status"
    return None


def _emit(n: int, e: Dict[str, Any]) -> Parsed:
    err = _need(e)
    return (n, None, err) if err else (n, e, None)


# ------------------------------------------------------------------------------ cloudflare
_CF_BLOCK = {"block", "challenge", "jschallenge", "js_challenge", "managedchallenge", "managed_challenge", "drop"}


def cloudflare(lines: List[str], cfg: Dict[str, Any]) -> Iterator[Parsed]:
    for n, line in enumerate(lines, 1):
        s = line.strip()
        if not s:
            continue
        try:
            o = json.loads(s)
        except ValueError:
            yield n, None, "not valid JSON"
            continue
        if not isinstance(o, dict):
            yield n, None, "not a JSON object"
            continue
        if o.get("content") == "test" and "filename" in o:
            continue  # Logpush destination ownership test
        uri = o.get("ClientRequestURI") or o.get("ClientRequestPath")
        path, query = _split(uri)
        action = str(o.get("SecurityAction") or o.get("WAFAction") or "").lower().replace(" ", "")
        latency = _float(o.get("EdgeTimeToFirstByteMs"))
        if latency is None:
            latency = _float(o.get("OriginResponseDurationMs"))
        yield _emit(n, _ev(ts=_parse_time(o.get("EdgeStartTimestamp") or o.get("Datetime")), host=o.get("ClientRequestHost"),
                           method=o.get("ClientRequestMethod") or "GET", path=path, query=query,
                           status=_int(o.get("EdgeResponseStatus") or o.get("OriginResponseStatus")),
                           bytes=_int(o.get("EdgeResponseBytes")), ua=o.get("ClientRequestUserAgent") or "", ip=o.get("ClientIP"),
                           latency_ms=latency, cache=o.get("CacheCacheStatus"),
                           waf=(action in _CF_BLOCK) if action or "SecurityAction" in o or "WAFAction" in o else None,
                           request_id=o.get("RayID"), edge=o.get("EdgeColoCode"),
                           cdn_bot_category=o.get("VerifiedBotCategory") or None,
                           signature_agent=((o.get("RequestHeaders") or {}).get("signature-agent") if isinstance(o.get("RequestHeaders"), dict) else None)))


# ------------------------------------------------------------------------------ cloudfront (standard, W3C files)
def _cf_row(f: Dict[str, str], n: int, waf: Optional[bool] = None) -> Parsed:
    ua = unquote(unquote(f.get("cs(User-Agent)") or f.get("cs-user-agent") or ""))
    if f.get("timestamp"):
        ts = _parse_time(f["timestamp"].split(".")[0]) if "." in f["timestamp"] else _parse_time(f["timestamp"])
        if ts and "." in f["timestamp"]:
            ts = ts.replace(microsecond=int(float("0." + f["timestamp"].split(".")[1]) * 1e6))
    else:
        ts = _parse_time(f"{f.get('date', '')}T{f.get('time', '')}+00:00")
    q = f.get("cs-uri-query") or ""
    tt = _float(f.get("time-taken"))
    return _emit(n, _ev(ts=ts, host=f.get("x-host-header") or f.get("cs-host") or f.get("cs(Host)"), method=f.get("cs-method") or "GET",
                        path=unquote(f.get("cs-uri-stem") or "/"), query="" if q == "-" else q, status=_int(f.get("sc-status")),
                        bytes=_int(f.get("sc-bytes")), ua=ua, ip=f.get("c-ip"), latency_ms=round(tt * 1000, 1) if tt is not None else None,
                        cache=f.get("x-edge-result-type"), waf=waf, request_id=f.get("x-edge-request-id"), edge=f.get("x-edge-location")))


def cloudfront(lines: List[str], cfg: Dict[str, Any]) -> Iterator[Parsed]:
    fields = list(CLOUDFRONT_DEFAULT_FIELDS)
    for n, line in enumerate(lines, 1):
        if line.startswith("#Fields:"):
            fields = line[len("#Fields:"):].split()
            continue
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 9:
            yield n, None, f"expected tab-separated CloudFront fields, found {len(parts)}"
            continue
        yield _cf_row(dict(zip(fields, parts)), n)


def cloudfront_realtime(lines: List[str], cfg: Dict[str, Any]) -> Iterator[Parsed]:
    fields = cfg.get("fields") or CLOUDFRONT_REALTIME_FIELDS
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        parts = line.rstrip("\n").split("\t")
        if len(parts) != len(fields):
            yield n, None, f"expected {len(fields)} fields in the configured order, found {len(parts)}"
            continue
        yield _cf_row(dict(zip(fields, parts)), n)


# ------------------------------------------------------------------------------ fastly
def fastly(lines: List[str], cfg: Dict[str, Any]) -> Iterator[Parsed]:
    for n, o, err in _json_objects(lines):
        if err:
            yield n, None, err
            continue
        path, query = _split(o.get("url") or o.get("path"))
        w = o.get("waf_blocked")
        yield _emit(n, _ev(ts=_parse_time(o.get("timestamp")), host=o.get("host"), method=o.get("method") or "GET", path=path, query=query,
                           status=_int(o.get("status")), bytes=_int(o.get("bytes")), ua=o.get("user_agent") or "",
                           ip=o.get("client_ip"), latency_ms=_float(o.get("duration_ms")), cache=o.get("cache_status"),
                           waf=(str(w).lower() in ("1", "true", "yes")) if w not in (None, "") else None,
                           request_id=o.get("request_id"), edge=o.get("pop"), signature_agent=o.get("signature_agent") or None))


# ------------------------------------------------------------------------------ vercel
_VERCEL_BLOCK = {"deny", "challenge", "rate_limit"}


def vercel(lines: List[str], cfg: Dict[str, Any]) -> Iterator[Parsed]:
    for n, o, err in _json_objects(lines):
        if err:
            yield n, None, err
            continue
        p = o.get("proxy")
        if not isinstance(p, dict):
            continue  # build / function output, not a request
        uas = p.get("userAgent")
        ua = uas[0] if isinstance(uas, list) and uas else (uas or "")
        path, query = _split(p.get("path"))
        waf = p.get("wafAction")
        yield _emit(n, _ev(ts=_parse_time(p.get("timestamp") or o.get("timestamp")), host=p.get("host") or o.get("host"),
                           method=p.get("method") or "GET", path=path, query=query, status=_int(p.get("statusCode") or o.get("statusCode")),
                           bytes=_int(p.get("responseByteSize")), ua=ua, ip=p.get("clientIp"), latency_ms=_float(p.get("duration")),
                           cache=p.get("vercelCache"), waf=(str(waf).lower() in _VERCEL_BLOCK) if waf else False,
                           request_id=o.get("requestId") or p.get("requestId") or o.get("id"), edge=p.get("region")))


# ------------------------------------------------------------------------------ generic
_GEN = {
    "ts": ("timestamp", "time", "@timestamp", "date", "EdgeStartTimestamp", "ts"),
    "host": ("host", "hostname", "http_host", "ClientRequestHost", "server_name"),
    "method": ("method", "request_method", "http_method", "ClientRequestMethod"),
    "uri": ("url", "uri", "request_uri", "path", "ClientRequestURI", "cs-uri-stem"),
    "status": ("status", "status_code", "statusCode", "EdgeResponseStatus", "sc-status"),
    "bytes": ("bytes", "body_bytes_sent", "bytes_sent", "response_bytes", "sc-bytes", "EdgeResponseBytes"),
    "ua": ("user_agent", "userAgent", "http_user_agent", "ClientRequestUserAgent", "agent"),
    "ip": ("client_ip", "ip", "remote_addr", "ClientIP", "c-ip", "clientIp"),
    "latency": ("duration_ms", "latency_ms", "request_time_ms", "response_time_ms"),
    "latency_s": ("request_time", "time_taken"),
    "id": ("request_id", "requestId", "id", "RayID"),
}


def _pick(o: Dict[str, Any], key: str) -> Any:
    return next((o[f] for f in _GEN[key] if f in o and o[f] not in (None, "")), None)


def generic(lines: List[str], cfg: Dict[str, Any]) -> Iterator[Parsed]:
    for n, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("{"):
            try:
                o = json.loads(s)
            except ValueError:
                yield n, None, "not valid JSON"
                continue
            path, query = _split(_pick(o, "uri"))
            lat = _float(_pick(o, "latency"))
            if lat is None and _float(_pick(o, "latency_s")) is not None:
                lat = round(_float(_pick(o, "latency_s")) * 1000, 1)  # type: ignore[operator]
            yield _emit(n, _ev(ts=_parse_time(_pick(o, "ts")), host=_pick(o, "host"), method=_pick(o, "method") or "GET", path=path,
                               query=query, status=_int(_pick(o, "status")), bytes=_int(_pick(o, "bytes")), ua=_pick(o, "ua") or "",
                               ip=_pick(o, "ip"), latency_ms=lat, request_id=_pick(o, "id")))
            continue
        m = CLF.match(s)
        if not m:
            yield n, None, "not JSON and not Combined/Common Log Format"
            continue
        path, query = _split(m.group("path"))
        yield _emit(n, _ev(ts=_parse_time(m.group("time")), method=m.group("method"), path=path, query=query, status=_int(m.group("status")),
                           bytes=_int(m.group("bytes")), ua=m.group("agent") or "", ip=m.group("ip"), host=cfg.get("default_host")))


def _json_objects(lines: List[str]) -> Iterator[Tuple[int, Dict[str, Any], Optional[str]]]:
    for n, line in enumerate(lines, 1):
        s = line.strip()
        if not s:
            continue
        try:
            o = json.loads(s)
        except ValueError:
            yield n, {}, "not valid JSON"
            continue
        if not isinstance(o, dict):
            yield n, {}, "not a JSON object"
            continue
        yield n, o, None


def akamai(lines: List[str], cfg: Dict[str, Any]) -> Iterator[Parsed]:
    """Akamai DataStream 2 JSON lines."""
    for n, o, err in _json_objects(lines):
        if err:
            yield n, None, err
            continue
        path, query = _split(o.get("reqPath") or o.get("url") or "/")
        if o.get("queryStr") and not query:
            query = str(o["queryStr"]).lstrip("?")
        ts = _parse_time(o.get("reqTimeSec") or o.get("timestamp"))
        lat = _float(o.get("turnAroundTimeMSec") or o.get("reqEndTimeMSec") or o.get("timeToFirstByte"))
        waf_flag = bool(o.get("securityRules") or str(o.get("wafAction") or "").lower() in ("deny", "block", "alert"))
        cache = "hit" if str(o.get("cacheStatus") or "") == "1" else ("miss" if str(o.get("cacheStatus") or "") == "0" else o.get("cacheStatus"))
        yield _emit(
            n,
            _ev(
                ts=ts,
                host=o.get("reqHost") or cfg.get("default_host"),
                method=o.get("reqMethod") or "GET",
                path=path,
                query=query,
                status=_int(o.get("statusCode")),
                bytes=_int(o.get("bytes") or o.get("totalBytes")),
                ua=unquote(str(o.get("UA") or o.get("userAgent") or "")),
                ip=o.get("cliIP"),
                latency_ms=lat,
                cache=cache,
                waf=waf_flag,
                request_id=o.get("reqId"),
                edge=o.get("edgeIP") or o.get("city"),
            ),
        )


def wordpress(lines: List[str], cfg: Dict[str, Any]) -> Iterator[Parsed]:
    """WordPress plugin JSON lines or Apache/Nginx access logs."""
    for n, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("{"):
            try:
                o = json.loads(s)
            except ValueError:
                yield n, None, "not valid JSON"
                continue
            path, query = _split(o.get("request_uri") or o.get("uri") or o.get("path") or "/")
            yield _emit(
                n,
                _ev(
                    ts=_parse_time(o.get("timestamp") or o.get("ts") or o.get("time")),
                    host=o.get("host") or o.get("site_host") or cfg.get("default_host"),
                    method=o.get("method") or o.get("request_method") or "GET",
                    path=path,
                    query=query,
                    status=_int(o.get("status") or o.get("http_status") or 200),
                    bytes=_int(o.get("bytes") or o.get("content_length")),
                    ua=str(o.get("user_agent") or o.get("ua") or ""),
                    ip=o.get("remote_addr") or o.get("ip"),
                    latency_ms=_float(o.get("duration_ms") or o.get("latency_ms")),
                    request_id=o.get("request_id"),
                ),
            )
            continue
        m = CLF.match(s)
        if not m:
            yield n, None, "not valid WordPress JSON or Combined Log Format"
            continue
        path, query = _split(m.group("path"))
        yield _emit(
            n,
            _ev(
                ts=_parse_time(m.group("time")),
                method=m.group("method"),
                path=path,
                query=query,
                status=_int(m.group("status")),
                bytes=_int(m.group("bytes")),
                ua=m.group("agent") or "",
                ip=m.group("ip"),
                host=cfg.get("default_host"),
            ),
        )


ADAPTERS = {
    "cloudflare": cloudflare,
    "cloudfront": cloudfront,
    "cloudfront_realtime": cloudfront_realtime,
    "fastly": fastly,
    "vercel": vercel,
    "akamai": akamai,
    "wordpress": wordpress,
    "generic": generic,
}


def to_lines(provider: str, text: str) -> List[str]:
    """Raw body → lines. A JSON array body (Vercel, Fastly array mode) becomes one compact JSON object per line."""
    s = text.lstrip()
    if s.startswith("[") and provider in ("vercel", "fastly", "generic", "cloudflare", "akamai", "wordpress"):
        try:
            arr = json.loads(s)
            if isinstance(arr, list):
                return [json.dumps(x, separators=(",", ":"), ensure_ascii=False) for x in arr]
        except ValueError:
            pass
    return text.splitlines()


def parse(provider: str, lines: List[str], cfg: Optional[Dict[str, Any]] = None) -> Iterator[Parsed]:
    if provider not in ADAPTERS:
        raise ValueError(f"Unknown provider {provider!r}.")
    return ADAPTERS[provider](lines, cfg or {})


def now() -> datetime:
    return datetime.now(timezone.utc)
