"""AI crawler telemetry API.

* ``/api/v1/projects/{project_id}/crawler-telemetry/...`` – workspace screens and source management. Reading needs
  audit:read; sources, settings, uploads and alert actions need audit:create.
* ``/api/v1/telemetry/ingest/{source_id}``   – CDN log delivery (Cloudflare Logpush, Fastly, Vercel, generic). No user
  session: the source's credentials authenticate the delivery and decide the tenant.
* ``/api/v1/telemetry/firehose/{source_id}`` – CloudFront real-time logs through Kinesis Data Firehose (HTTP endpoint).
* ``/.well-known/fastly/logging/challenge``  – Fastly's endpoint-ownership check (SHA-256 of authorised service ids).
"""
from __future__ import annotations

import asyncio
import hashlib
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from app.core.security.client_ip import client_ip
from app.crawler_telemetry import alerts, analytics, ingest, parsers, registry, s3, store
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission

router = APIRouter(prefix="/projects", tags=["AI Crawler Telemetry"])
ingest_router = APIRouter(prefix="/telemetry", tags=["AI Crawler Telemetry Ingestion"])
root_router = APIRouter(tags=["AI Crawler Telemetry Ingestion"])
S = "/{project_id}/crawler-telemetry"
_read = require_permission("audit:read")
_write = require_permission("audit:create")


def _project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")


def _actor(user: UserIdentity) -> str:
    return getattr(user, "user_id", None) or getattr(user, "email", None) or "user"


class F:
    """Query filters shared by every analytics screen."""

    def __init__(self, days: int = Query(30, ge=1, le=395), bot: Optional[str] = Query(None, max_length=80),
                 intent: Optional[str] = Query(None, pattern="^(RETRIEVAL|INDEXER|TRAINING|SHOPPING_AGENT|OTHER|UNKNOWN)$"),
                 verification: Optional[str] = Query(None, pattern="^(VERIFIED_IP|UNVERIFIED_IP|USER_AGENT_ONLY|UNKNOWN)$"),
                 source_id: Optional[str] = Query(None, max_length=40), ai_only: bool = False,
                 status_class: Optional[str] = Query(None, pattern="^[1-5]xx$")):
        self.f = analytics.Filters(days, bot, intent, verification, source_id, ai_only, status_class)


# ------------------------------------------------------------------------------ setup instructions
def _base_url(request: Request) -> str:
    from app.core.config import settings

    return (getattr(settings, "PUBLIC_API_URL", None) or str(request.base_url)).rstrip("/")


def setup(provider: str, sid: str, base: str, token: Optional[str], cfg: Dict[str, Any]) -> Dict[str, Any]:
    url = f"{base}/api/v1/telemetry/ingest/{sid}"
    tok = token or "<your ingestion token: rotate it to see a new one>"
    if provider == "cloudflare":
        fields = ("ClientIP,ClientRequestHost,ClientRequestMethod,ClientRequestURI,ClientRequestUserAgent,EdgeResponseStatus,"
                  "EdgeResponseBytes,EdgeStartTimestamp,EdgeTimeToFirstByteMs,CacheCacheStatus,RayID,EdgeColoCode,SecurityAction,"
                  "VerifiedBotCategory")
        return {"endpoint": url, "steps": [
            "Cloudflare dashboard → Analytics & Logs → Logpush → Create a Logpush job → HTTP destination.",
            f"Destination: {url}?header_X-Dristik-Token={tok}",
            "Dataset: HTTP requests. Fields: " + fields + ". Timestamp format: RFC3339.",
            "Cloudflare sends a test file when the job is created; it is acknowledged and not stored."],
            "api_example": {"destination_conf": f"{url}?header_X-Dristik-Token={tok}", "dataset": "http_requests",
                            "output_options": {"field_names": fields.split(","), "timestamp_format": "rfc3339"}}}
    if provider == "cloudfront":
        return {"endpoint": None, "steps": [
            "CloudFront → your distribution → Logging → Standard logging to an S3 bucket.",
            "Create an IAM user with read-only access to that bucket/prefix (s3:ListBucket, s3:GetObject) and enter its key here.",
            "Dristik pulls new log files every hour. You can also upload log files (.gz or plain) from Provider Integrations."],
            "iam_policy": {"Version": "2012-10-17", "Statement": [
                {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": f"arn:aws:s3:::{cfg.get('s3_bucket') or '<bucket>'}"},
                {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": f"arn:aws:s3:::{cfg.get('s3_bucket') or '<bucket>'}/{cfg.get('s3_prefix') or ''}*"}]}}
    if provider == "cloudfront_realtime":
        return {"endpoint": f"{base}/api/v1/telemetry/firehose/{sid}", "steps": [
            "Kinesis Data Firehose → Create stream → Destination: HTTP endpoint.",
            f"HTTP endpoint URL: {base}/api/v1/telemetry/firehose/{sid}. Access key: {tok}. Content encoding: GZIP.",
            "CloudFront → Telemetry → Real-time logs → Create configuration with the fields below, in this order, sending to that Firehose stream.",
            "Fields: " + ", ".join(cfg.get("fields") or parsers.CLOUDFRONT_REALTIME_FIELDS)]}
    if provider == "fastly":
        return {"endpoint": url, "steps": [
            "Fastly → your service → Logging → HTTPS endpoint.",
            f"URL: {url}. Method: POST. Content type: application/json. JSON log entry format: newline delimited.",
            f"Custom header: X-Dristik-Token = {tok}. Gzip compression: on.",
            "Log format: paste the format below.",
            f"Fastly checks endpoint ownership at {base}/.well-known/fastly/logging/challenge; service ids "
            f"{', '.join(cfg.get('service_ids') or []) or '(add your service id to this source)'} are authorised."],
            "log_format": parsers.FASTLY_FORMAT}
    if provider == "vercel":
        return {"endpoint": url, "steps": [
            "Vercel → Team settings → Log Drains → Add drain → Custom endpoint.",
            f"URL: {url}. Format: NDJSON (or JSON). Sources: Edge, Static, Lambda, Firewall.",
            "Copy Vercel's signature verification secret into this source; every delivery is checked against x-vercel-signature.",
            "If Vercel asks for endpoint verification, paste its verification token into this source; it is returned as x-vercel-verify."]}
    if provider == "akamai":
        return {
            "endpoint": url,
            "steps": [
                "Akamai Control Center → DataStream 2 → Create stream → Destination: Custom HTTPS.",
                f"Endpoint URL: {url}. Custom header: X-Dristik-Token = {tok}.",
                "Log format: JSON (one object per line). Enable fields: reqTimeSec, reqHost, reqMethod, reqPath, queryStr, statusCode, bytes, UA, cliIP, turnAroundTimeMSec, cacheStatus, securityRules, reqId.",
            ],
        }
    if provider == "wordpress":
        return {
            "endpoint": url,
            "steps": [
                "Configure a lightweight WordPress mu-plugin or server log forwarder to POST JSON lines on AI bot user agents.",
                f"Destination: {url}. Header: Authorization: Bearer {tok}.",
                'JSON keys: {"timestamp","host","method","request_uri","status","user_agent","remote_addr","duration_ms"}.',
            ],
        }
    return {"endpoint": url, "steps": [
        f"POST log lines (JSON lines or Nginx/Apache combined format, optionally gzip) to {url}.",
        f"Authenticate with Authorization: Bearer {tok}" + (", and sign each request (required for this source)." if cfg.get("require_signature") else "."),
        "Signing: X-Dristik-Timestamp (Unix seconds), X-Dristik-Nonce (unique), X-Dristik-Signature = hex HMAC-SHA256(signing secret, "
        "\"<timestamp>.<nonce>.\" + body)."]}


# ------------------------------------------------------------------------------ meta / settings
@router.get(S + "/meta")
def meta(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"providers": parsers.PROVIDERS, "waf_reported": parsers.WAF_REPORTED, "intents": registry.INTENT_LABELS,
            "verification_states": list(registry.VERIFICATION_STATES), "rules": alerts.RULES, "registry": registry.public(),
            "fastly_format": parsers.FASTLY_FORMAT, "cloudfront_realtime_fields": parsers.CLOUDFRONT_REALTIME_FIELDS}


class SettingsIn(BaseModel):
    important_urls: Optional[List[str]] = Field(None, max_length=2000)
    custom_ranges: Optional[Dict[str, List[str]]] = None
    raw_retention_days: Optional[int] = Field(None, ge=1, le=90)
    event_retention_days: Optional[int] = Field(None, ge=7, le=730)
    rate_limit_per_minute: Optional[int] = Field(None, ge=10, le=10000)
    max_events_per_day: Optional[int] = Field(None, ge=1000, le=50_000_000)
    muted_rules: Optional[List[str]] = None
    thresholds: Optional[Dict[str, float]] = None


@router.get(S + "/settings")
def get_settings(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return store.settings(user.org_id, project_id)


@router.put(S + "/settings")
def put_settings(project_id: str, body: SettingsIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    import ipaddress

    _project(user, project_id)
    data = body.model_dump(exclude_none=True)
    for tok, cidrs in (data.get("custom_ranges") or {}).items():
        if tok not in {c["token"] for c in registry.CRAWLERS}:
            raise HTTPException(status_code=400, detail=f"Unknown crawler {tok}.")
        for c in cidrs:
            try:
                ipaddress.ip_network(c, strict=False)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"{c} is not a valid IP range.")
    bad = [r for r in data.get("muted_rules") or [] if r not in alerts.RULES]
    if bad:
        raise HTTPException(status_code=400, detail=f"Unknown rules: {', '.join(bad)}.")
    return store.save_settings(user.org_id, project_id, data)


# ------------------------------------------------------------------------------ analytics screens
@router.get(S + "/summary")
def summary(project_id: str, q: F = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return analytics.summary(user.org_id, project_id, q.f)


@router.get(S + "/bots")
def bots_explorer(project_id: str, q: F = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return analytics.bots_explorer(user.org_id, project_id, q.f)


@router.get(S + "/verification")
def verification(project_id: str, q: F = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return analytics.verification_status(user.org_id, project_id, q.f)


@router.get(S + "/timeline")
def timeline(project_id: str, q: F = Depends(), granularity: str = Query("day", pattern="^(day|hour)$"),
             group_by: str = Query("bot", pattern="^(bot|intent|verification|status)$"), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return analytics.timeline(user.org_id, project_id, q.f, granularity, group_by)


@router.get(S + "/urls")
def urls(project_id: str, q: F = Depends(), search: str = Query("", max_length=200), sort: str = Query("requests"),
         limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return analytics.urls(user.org_id, project_id, q.f, search, sort, limit, offset)


@router.get(S + "/urls/detail")
def url_detail(project_id: str, url_key: str = Query(..., max_length=2100), q: F = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return analytics.url_detail(user.org_id, project_id, url_key, q.f)


@router.get(S + "/errors")
def errors(project_id: str, q: F = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return analytics.errors(user.org_id, project_id, q.f)


@router.get(S + "/performance")
def performance(project_id: str, q: F = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return analytics.performance(user.org_id, project_id, q.f)


@router.get(S + "/citations-link")
def citations_link(
    project_id: str,
    q: F = Depends(),
    limit: int = Query(200, ge=1, le=500),
    user: UserIdentity = Depends(_read),
) -> Dict[str, Any]:
    _project(user, project_id)
    return analytics.crawl_vs_citations(user.org_id, project_id, q.f, limit=limit)


@router.get(S + "/events")
def events(project_id: str, q: F = Depends(), ids: Optional[str] = Query(None, max_length=2000), limit: int = Query(100, ge=1, le=500),
           offset: int = Query(0, ge=0), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return analytics.events(user.org_id, project_id, q.f, limit, offset, ids.split(",")[:100] if ids else None)


@router.get(S + "/events/{event_id}")
def event(project_id: str, event_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    e = analytics.event_detail(user.org_id, project_id, event_id)
    if not e:
        raise HTTPException(status_code=404, detail="Event not found.")
    return e


# ------------------------------------------------------------------------------ sources / ingestion history
class SourceIn(BaseModel):
    provider: str = Field(..., pattern="^(cloudflare|cloudfront|cloudfront_realtime|fastly|vercel|akamai|wordpress|generic)$")
    name: str = Field(..., min_length=1, max_length=120)
    service_ids: List[str] = Field(default_factory=list, max_length=20)      # fastly
    s3_bucket: Optional[str] = Field(None, max_length=63, pattern=r"^[a-z0-9][a-z0-9.\-]{1,61}[a-z0-9]$")
    s3_prefix: Optional[str] = Field(None, max_length=500)
    aws_region: Optional[str] = Field(None, max_length=30, pattern=r"^[a-z]{2}(-[a-z]+)+-\d$")
    aws_access_key_id: Optional[str] = Field(None, max_length=128)
    aws_secret_access_key: Optional[str] = Field(None, max_length=256)
    vercel_secret: Optional[str] = Field(None, max_length=256)
    vercel_verify_token: Optional[str] = Field(None, max_length=256)
    fields: Optional[List[str]] = Field(None, max_length=60)                  # cloudfront real-time field order
    require_signature: bool = False


class SourcePatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    status: Optional[str] = Field(None, pattern="^(active|paused)$")
    service_ids: Optional[List[str]] = Field(None, max_length=20)
    s3_prefix: Optional[str] = Field(None, max_length=500)
    require_signature: Optional[bool] = None
    vercel_verify_token: Optional[str] = Field(None, max_length=256)


def _source(user: UserIdentity, pid: str, sid: str) -> Dict[str, Any]:
    s = store.get_source(user.org_id, pid, sid)
    if not s:
        raise HTTPException(status_code=404, detail="Source not found.")
    return s


@router.get(S + "/sources")
def list_sources(project_id: str, request: Request, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    base = _base_url(request)
    out = []
    for s in store.sources(user.org_id, project_id):
        recent = store.batches(user.org_id, project_id, source_id=s["source_id"], limit=50)
        out.append({**store.public_source(s), "setup": setup(s["provider"], s["source_id"], base, None, s.get("config") or {}),
                    "recent": {"batches": len(recent), "stored": sum(b["stored"] for b in recent), "rejected": sum(b["rejected"] for b in recent),
                               "duplicates": sum(b["duplicates"] for b in recent)}})
    return {"sources": out, "providers": parsers.PROVIDERS}


@router.post(S + "/sources", status_code=201)
def create_source(project_id: str, body: SourceIn, request: Request, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    import secrets as _secrets

    from app.connectors.crypto_keyring import encrypt

    _project(user, project_id)
    cfg: Dict[str, Any] = {"require_signature": body.require_signature}
    secret_plain: Optional[str] = None
    if body.provider == "fastly":
        cfg["service_ids"] = [s.strip() for s in body.service_ids if s.strip()]
    if body.provider == "cloudfront" and (body.s3_bucket or body.aws_access_key_id):
        if not (body.s3_bucket and body.aws_region and body.aws_access_key_id and body.aws_secret_access_key):
            raise HTTPException(status_code=400, detail="S3 pulling needs the bucket, region, access key id and secret access key.")
        cfg.update({"s3_bucket": body.s3_bucket, "s3_prefix": body.s3_prefix or "", "aws_region": body.aws_region,
                    "aws_access_key_id": body.aws_access_key_id})
        secret_plain = body.aws_secret_access_key
    if body.provider == "cloudfront_realtime":
        cfg["fields"] = body.fields or list(parsers.CLOUDFRONT_REALTIME_FIELDS)
    if body.provider == "vercel":
        if not body.vercel_secret:
            raise HTTPException(status_code=400, detail="Vercel drains are verified by signature: paste the drain's signature secret.")
        secret_plain = body.vercel_secret
        if body.vercel_verify_token:
            cfg["vercel_verify_token"] = body.vercel_verify_token
    signing_secret = None
    if body.provider in ("generic", "fastly", "cloudflare"):
        signing_secret = "cts_" + _secrets.token_urlsafe(32)
        secret_plain = signing_secret
    s = store.add_source(user.org_id, project_id, body.provider, body.name.strip(), cfg, encrypt(secret_plain) if secret_plain else None, _actor(user))
    token = s.pop("token")
    return {**store.public_source(s), "token": token, "signing_secret": signing_secret,
            "setup": setup(body.provider, s["source_id"], _base_url(request), token, cfg),
            "notice": "Copy the token" + (" and signing secret" if signing_secret else "") + " now: they are not shown again."}


@router.patch(S + "/sources/{source_id}")
def patch_source(project_id: str, source_id: str, body: SourcePatch, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    s = _source(user, project_id, source_id)
    cfg = dict(s.get("config") or {})
    upd: Dict[str, Any] = {}
    if body.name:
        upd["name"] = body.name.strip()
    if body.status:
        upd["status"] = body.status
    for k in ("service_ids", "s3_prefix", "require_signature", "vercel_verify_token"):
        v = getattr(body, k)
        if v is not None:
            cfg[k] = v
    upd["config"] = cfg
    store.update_source(user.org_id, project_id, source_id, **upd)
    return store.public_source(_source(user, project_id, source_id))


@router.delete(S + "/sources/{source_id}")
def delete_source(project_id: str, source_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    _source(user, project_id, source_id)
    store.delete_source(user.org_id, project_id, source_id)
    return {"deleted": source_id, "note": "Stored events are kept until their retention ends."}


@router.post(S + "/sources/{source_id}/rotate")
def rotate(project_id: str, source_id: str, request: Request, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    s = _source(user, project_id, source_id)
    token = store.rotate_token(user.org_id, project_id, source_id)
    return {"token": token, "setup": setup(s["provider"], source_id, _base_url(request), token, s.get("config") or {}),
            "notice": "The old token stops working now. Update the CDN configuration with the new one."}


@router.post(S + "/sources/{source_id}/upload")
async def upload(project_id: str, source_id: str, request: Request, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Raw log file as the request body (plain text or gzip), e.g. CloudFront log files downloaded from S3."""
    _project(user, project_id)
    s = _source(user, project_id, source_id)
    if int(request.headers.get("content-length") or 0) > ingest.MAX_BODY:
        raise HTTPException(status_code=413, detail="Upload is larger than 50 MB.")
    try:
        raw = await _read_body(request)
        return await ingest.ingest(s, raw, {}, auth_method=f"user_upload:{_actor(user)}")
    except ingest.IngestError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.post(S + "/sources/{source_id}/pull")
async def pull_now(project_id: str, source_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    s = _source(user, project_id, source_id)
    if s["provider"] != "cloudfront" or not (s.get("config") or {}).get("s3_bucket"):
        raise HTTPException(status_code=400, detail="Only CloudFront sources with an S3 bucket can be pulled.")
    return await s3.pull(s)


@router.get(S + "/batches")
def list_batches(project_id: str, source_id: Optional[str] = None, limit: int = Query(200, ge=1, le=1000),
                 user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    rows = store.batches(user.org_id, project_id, source_id=source_id, limit=limit)
    for b in rows:
        b.pop("raw_path", None)
    return {"batches": rows}


@router.get(S + "/batches/{batch_id}")
def get_batch(project_id: str, batch_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    b = store.get_batch(user.org_id, project_id, batch_id)
    if not b:
        raise HTTPException(status_code=404, detail="Delivery not found.")
    b["raw_available"] = bool(b.pop("raw_path", None))
    return b


# ------------------------------------------------------------------------------ alerts
class AlertAction(BaseModel):
    note: Optional[str] = Field(None, max_length=500)


@router.get(S + "/alerts")
def list_alerts(project_id: str, status: Optional[str] = Query(None, pattern="^(open|acknowledged|resolved)$"),
                user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"alerts": store.alerts(user.org_id, project_id, status), "rules": alerts.RULES,
            "thresholds": store.settings(user.org_id, project_id)["thresholds"]}


@router.post(S + "/alerts/evaluate")
def evaluate(project_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return alerts.evaluate(user.org_id, project_id)


@router.post(S + "/alerts/{alert_id}/{action}")
def alert_action(project_id: str, alert_id: str, action: str, body: AlertAction, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    a = store.get_alert(user.org_id, project_id, alert_id)
    if not a:
        raise HTTPException(status_code=404, detail="Alert not found.")
    if action == "acknowledge":
        store.set_alert(user.org_id, project_id, alert_id, status="acknowledged", acknowledged_by=_actor(user), acknowledged_at=store.now())
    elif action == "resolve":
        store.set_alert(user.org_id, project_id, alert_id, status="resolved", resolved_at=store.now(),
                        resolution=f"Resolved by {_actor(user)}" + (f": {body.note}" if body.note else ""))
    elif action == "reopen":
        store.set_alert(user.org_id, project_id, alert_id, status="open", resolved_at=None, resolution=None)
    else:
        raise HTTPException(status_code=400, detail="Action must be acknowledge, resolve or reopen.")
    return store.get_alert(user.org_id, project_id, alert_id)  # type: ignore[return-value]


# ------------------------------------------------------------------------------ public ingestion
def _client_ip(request: Request) -> Optional[str]:
    return client_ip(request) or None


async def _read_body(request: Request) -> bytes:
    """The body, refused as soon as it passes the limit: a chunked request carries no Content-Length."""
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > ingest.MAX_BODY:
            raise ingest.IngestError(413, "Payload too large.")
    return bytes(buf)


async def _receive(source_id: str, request: Request) -> Dict[str, Any]:
    if int(request.headers.get("content-length") or 0) > ingest.MAX_BODY:
        raise ingest.IngestError(413, "Payload too large.")
    src = await asyncio.to_thread(store.source_by_id, source_id)
    if not src:
        raise ingest.IngestError(401, "Missing or invalid ingestion credentials.")
    body = await _read_body(request)
    method = await asyncio.to_thread(ingest.authenticate, src, body, dict(request.headers))
    await asyncio.to_thread(ingest.rate_limit, src, await asyncio.to_thread(store.settings, src["org_id"], src["project_id"]))
    return await ingest.ingest(src, body, dict(request.headers), auth_method=method, remote_ip=_client_ip(request))


def _vercel_headers(source_id: str) -> Dict[str, str]:
    s = store.source_by_id(source_id)
    tok = ((s or {}).get("config") or {}).get("vercel_verify_token") if s and s["provider"] == "vercel" else None
    return {"x-vercel-verify": tok} if tok else {}


@ingest_router.post("/ingest/{source_id}")
async def ingest_endpoint(source_id: str, request: Request) -> Response:
    hdr = await asyncio.to_thread(_vercel_headers, source_id)
    try:
        res = await _receive(source_id, request)
        return JSONResponse(res, status_code=200 if res["status"] != "rejected" else 422, headers=hdr)
    except ingest.IngestError as exc:
        h = {**hdr, **({"Retry-After": str(exc.retry_after)} if exc.retry_after else {})}
        return JSONResponse({"error": exc.message}, status_code=exc.status, headers=h)


@ingest_router.get("/ingest/{source_id}")
async def ingest_probe(source_id: str) -> Response:
    """Endpoint verification (Vercel's x-vercel-verify) and reachability checks. Reveals nothing about the source."""
    return JSONResponse({"ok": True}, headers=await asyncio.to_thread(_vercel_headers, source_id))


@ingest_router.post("/firehose/{source_id}")
async def firehose(source_id: str, request: Request) -> Response:
    rid = request.headers.get("x-amz-firehose-request-id") or ""
    ts = int(time.time() * 1000)
    try:
        src = await asyncio.to_thread(store.source_by_id, source_id)
        if not src or src["provider"] != "cloudfront_realtime":
            raise ingest.IngestError(401, "Missing or invalid ingestion credentials.")
        res = await _receive(source_id, request)
        return JSONResponse({"requestId": rid, "timestamp": ts}, status_code=200 if res["status"] != "rejected" else 400)
    except ingest.IngestError as exc:
        return JSONResponse({"requestId": rid, "timestamp": ts, "errorMessage": exc.message}, status_code=exc.status)


@root_router.get("/.well-known/fastly/logging/challenge", include_in_schema=False)
def fastly_challenge() -> Response:
    ids = sorted({i for s in store.all_sources("fastly") for i in ((s.get("config") or {}).get("service_ids") or [])})
    return PlainTextResponse("\n".join(hashlib.sha256(i.encode()).hexdigest() for i in ids) + ("\n" if ids else ""))
