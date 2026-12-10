"""Pull CloudFront standard access logs from the customer's S3 bucket (read-only IAM key, stored encrypted).

Requests are signed with AWS Signature Version 4. Files are listed after the last processed key (CloudFront log names
sort by time), downloaded and ingested one by one; the cursor only moves past a file once it is stored, so a failure
is retried on the next run and duplicates are absorbed by event de-duplication.
"""
from __future__ import annotations

import hashlib
import hmac
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx

from app.crawler_telemetry import store

MAX_FILES_PER_RUN = 50
_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
transport: Optional[httpx.AsyncBaseTransport] = None  # tests inject a mock transport


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def canonical_query(query: Dict[str, str]) -> str:
    return "&".join(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in sorted(query.items()))


def signed_headers(method: str, host: str, path: str, query: Dict[str, str], region: str, access_key: str, secret_key: str,
                   now: Optional[datetime] = None) -> Dict[str, str]:
    now = now or datetime.now(timezone.utc)
    amz_date, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    payload = hashlib.sha256(b"").hexdigest()
    cq = canonical_query(query)
    headers = {"host": host, "x-amz-content-sha256": payload, "x-amz-date": amz_date}
    sh = ";".join(sorted(headers))
    canonical = "\n".join([method, quote(path, safe="/-_.~"), cq, "".join(f"{k}:{headers[k]}\n" for k in sorted(headers)), sh, payload])
    scope = f"{day}/{region}/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = _sign(_sign(_sign(_sign(("AWS4" + secret_key).encode(), day), region), "s3"), "aws4_request")
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    return {**headers, "Authorization": f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={sh}, Signature={sig}"}


async def _get(c: httpx.AsyncClient, bucket: str, region: str, key_path: str, query: Dict[str, str], ak: str, sk: str) -> httpx.Response:
    host = f"{bucket}.s3.{region}.amazonaws.com"
    cq = canonical_query(query)
    url = f"https://{host}{quote(key_path, safe='/-_.~')}" + (f"?{cq}" if cq else "")
    r = await c.get(url, headers=signed_headers("GET", host, key_path, query, region, ak, sk))
    if r.status_code != 200:
        code = ""
        try:
            code = ET.fromstring(r.text).findtext("Code") or ""
        except ET.ParseError:
            pass
        raise RuntimeError(f"S3 {r.status_code} {code}".strip())
    return r


async def list_new(c: httpx.AsyncClient, cfg: Dict[str, Any], sk: str, after: Optional[str]) -> List[Tuple[str, int]]:
    q = {"list-type": "2", "max-keys": str(MAX_FILES_PER_RUN), "prefix": cfg.get("s3_prefix") or ""}
    if after:
        q["start-after"] = after
    r = await _get(c, cfg["s3_bucket"], cfg["aws_region"], "/", q, cfg["aws_access_key_id"], sk)
    root = ET.fromstring(r.text)
    return [(e.findtext(f"{_NS}Key") or "", int(e.findtext(f"{_NS}Size") or 0)) for e in root.findall(f"{_NS}Contents")]


async def pull(src: Dict[str, Any]) -> Dict[str, Any]:
    from app.connectors.crypto_keyring import decrypt
    from app.crawler_telemetry import ingest

    cfg = src.get("config") or {}
    if not all(cfg.get(k) for k in ("s3_bucket", "aws_region", "aws_access_key_id")) or not src.get("secret_enc"):
        return {"status": "not_configured"}
    sk = decrypt(src["secret_enc"])
    done, errors, cursor = 0, [], src.get("cursor")
    async with httpx.AsyncClient(timeout=60, transport=transport) as c:
        try:
            keys = await list_new(c, cfg, sk, cursor)
        except Exception as exc:  # noqa: BLE001
            store.update_source(src["org_id"], src["project_id"], src["source_id"], last_status="error", last_error=str(exc)[:300])
            return {"status": "error", "error": str(exc)}
        for key, size in keys:
            if size > ingest.MAX_BODY:
                errors.append(f"{key}: larger than {ingest.MAX_BODY // 1048576} MB, skipped")
                cursor = key
                continue
            try:
                r = await _get(c, cfg["s3_bucket"], cfg["aws_region"], "/" + key, {}, cfg["aws_access_key_id"], sk)
                await ingest.ingest(src, r.content, {"content-encoding": "gzip" if key.endswith(".gz") else ""}, auth_method="s3_pull")
                cursor = key
                done += 1
            except Exception as exc:  # noqa: BLE001 - stop here; the next run retries this file
                errors.append(f"{key}: {exc}")
                break
    store.update_source(src["org_id"], src["project_id"], src["source_id"], cursor=cursor,
                        **({"last_status": "error", "last_error": errors[-1][:300]} if errors else {}))
    return {"status": "ok" if not errors else "partial", "files": done, "errors": errors, "cursor": cursor}


async def pull_all() -> Dict[str, int]:
    n = 0
    for s in store.all_sources("cloudfront"):
        if (s.get("config") or {}).get("s3_bucket"):
            await pull(s)
            n += 1
    return {"sources": n}
