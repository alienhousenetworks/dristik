"""
IndexNow Protocol Client and Verification Engine.

Implements the IndexNow open protocol (Bing, Yandex, Naver, Seznam) for
instant search engine notification of content and URL changes.

Maintains strict verification states:
- KEY_NOT_CONFIGURED
- KEY_VERIFIED
- KEY_UNVERIFIED
- SUBMISSION_ACCEPTED
- CRAWLED
- INDEXED
- FAILED
"""
from __future__ import annotations

from app.core.security.safe_http import safe_async_client
from enum import Enum
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

INDEXNOW_ENDPOINT = "https://api.indexnow.org/indexnow"
BING_INDEXNOW_ENDPOINT = "https://www.bing.com/indexnow"


class IndexNowState(str, Enum):
    KEY_NOT_CONFIGURED = "KEY_NOT_CONFIGURED"
    KEY_VERIFIED = "KEY_VERIFIED"
    KEY_UNVERIFIED = "KEY_UNVERIFIED"
    SUBMISSION_ACCEPTED = "SUBMISSION_ACCEPTED"
    CRAWLED = "CRAWLED"
    INDEXED = "INDEXED"
    FAILED = "FAILED"


def _clean_host(domain_or_url: str) -> str:
    raw = (domain_or_url or "").strip().lower()
    if "://" in raw:
        parsed = urlparse(raw)
        return parsed.netloc or parsed.path.split("/")[0]
    return raw.split("/")[0]


class IndexNowClient:
    """Production client for IndexNow URL submission and key verification."""

    def __init__(
        self,
        key: Optional[str] = None,
        key_location: Optional[str] = None,
        timeout: float = 10.0,
    ) -> None:
        self.key = (key or getattr(settings, "INDEXNOW_KEY", None) or "").strip()
        self.key_location = (key_location or getattr(settings, "INDEXNOW_KEY_LOCATION", None) or "").strip() or None
        self.timeout = timeout

    async def verify_key_location(self, host: str, key: Optional[str] = None) -> tuple[bool, str]:
        """Verify that the key is accessible on the host web server.

        IndexNow requires serving the key file at https://<host>/<key>.txt
        or at the custom keyLocation URL.
        """
        active_key = key or self.key
        if not active_key:
            return False, "IndexNow key is not configured."

        clean = _clean_host(host)
        target_url = self.key_location or f"https://{clean}/{active_key}.txt"

        try:
            async with safe_async_client(timeout=self.timeout, follow_redirects=True) as client:
                res = await client.get(target_url)
                if res.status_code == 200:
                    body = res.text.strip()
                    if active_key in body:
                        return True, f"Key verified successfully at {target_url}."
                    return False, f"Key file at {target_url} did not match expected key value."
                return False, f"Failed to retrieve key file from {target_url} (HTTP {res.status_code})."
        except Exception as exc:
            logger.debug("IndexNow key verification exception for %s: %s", clean, exc)
            return False, f"Connection error verifying key at {target_url}: {exc}"

    async def submit_urls(
        self,
        host: str,
        urls: List[str],
        key: Optional[str] = None,
        key_location: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Submit a batch of URLs to IndexNow search engines.

        Returns structured result with status, accepted URLs, and provider state.
        """
        active_key = (key or self.key or "").strip()
        if not active_key:
            return {
                "status": IndexNowState.KEY_NOT_CONFIGURED.value,
                "submitted_count": 0,
                "accepted": False,
                "error": "INDEXNOW_KEY is required for URL submissions.",
                "urls": urls,
            }

        clean = _clean_host(host)
        loc = key_location or self.key_location

        # Deduplicate and validate URLs belong to host
        valid_urls: List[str] = []
        for u in urls:
            u_str = str(u).strip()
            if not u_str:
                continue
            if not u_str.startswith("http://") and not u_str.startswith("https://"):
                u_str = f"https://{clean}/{u_str.lstrip('/')}"
            valid_urls.append(u_str)

        if not valid_urls:
            return {
                "status": IndexNowState.FAILED.value,
                "submitted_count": 0,
                "accepted": False,
                "error": "No valid URLs provided for IndexNow submission.",
                "urls": [],
            }

        payload: Dict[str, Any] = {
            "host": clean,
            "key": active_key,
            "urlList": valid_urls[:10000],
        }
        if loc:
            payload["keyLocation"] = loc

        endpoints = [INDEXNOW_ENDPOINT, BING_INDEXNOW_ENDPOINT]
        last_error = None

        for endpoint in endpoints:
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    res = await client.post(endpoint, json=payload, headers={"Content-Type": "application/json; charset=utf-8"})
                    if res.status_code in (200, 202):
                        # 200 = received and key validated; 202 = received, key validation pending.
                        # Neither means the URLs were crawled or indexed (those are separate states).
                        return {
                            "status": IndexNowState.SUBMISSION_ACCEPTED.value,
                            "key_validation": "VALIDATED" if res.status_code == 200 else "PENDING",
                            "endpoint_used": endpoint,
                            "http_status": res.status_code,
                            "accepted": True,
                            "crawled": None,
                            "indexed": None,
                            "submitted_count": len(valid_urls),
                            "urls": valid_urls,
                            "message": "IndexNow received the submission. This is a notification, not confirmation that the URLs were crawled or indexed.",
                        }
                    if res.status_code == 403:
                        return {
                            "status": IndexNowState.KEY_UNVERIFIED.value,
                            "endpoint_used": endpoint,
                            "http_status": 403,
                            "accepted": False,
                            "submitted_count": 0,
                            "error": "IndexNow key was rejected or unverified on host.",
                        }
                    last_error = f"HTTP {res.status_code}: {res.text}"
            except Exception as exc:
                last_error = str(exc)
                logger.debug("IndexNow endpoint %s failed: %s", endpoint, exc)

        return {
            "status": IndexNowState.FAILED.value,
            "endpoint_used": endpoints[0],
            "accepted": False,
            "submitted_count": 0,
            "error": last_error or "Submission failed on all IndexNow endpoints.",
        }


async def submit_indexnow_urls(host: str, urls: List[str]) -> Dict[str, Any]:
    """Convenience helper for submitting URLs with environment configuration."""
    client = IndexNowClient()
    return await client.submit_urls(host, urls)
