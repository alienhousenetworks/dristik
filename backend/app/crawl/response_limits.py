"""Bounded HTTP response reads for untrusted crawl targets.

The limit is enforced on decoded chunks, not just Content-Length, because the
header may be absent or dishonest and content can be compressed.
"""
from __future__ import annotations

from typing import Any


class ResponseTooLargeError(ValueError):
    """Raised when a response exceeds the configured decoded-byte budget."""


async def read_response_limited(response: Any, max_bytes: int) -> bytes:
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")

    declared = response.headers.get("content-length")
    if declared:
        try:
            if int(declared) > max_bytes:
                raise ResponseTooLargeError(
                    f"response exceeds configured {max_bytes}-byte limit"
                )
        except ValueError as exc:
            if isinstance(exc, ResponseTooLargeError):
                raise
            # Ignore malformed Content-Length; the streaming limit remains authoritative.

    body = bytearray()
    async for chunk in response.aiter_bytes():
        if not chunk:
            continue
        if len(body) + len(chunk) > max_bytes:
            raise ResponseTooLargeError(
                f"response exceeds configured {max_bytes}-byte limit"
            )
        body.extend(chunk)
    return bytes(body)


async def read_response_prefix(response: Any, max_bytes: int) -> tuple[bytes, bool]:
    """Read at most `max_bytes` of the decoded body. Returns (body, truncated).

    Unlike `read_response_limited`, an oversized body is cut rather than rejected, so a
    huge page can still be analysed from its first `max_bytes`.
    """
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    body = bytearray()
    truncated = False
    async for chunk in response.aiter_bytes():
        if not chunk:
            continue
        room = max_bytes - len(body)
        if len(chunk) > room:
            body.extend(chunk[:room])
            truncated = True
            break
        body.extend(chunk)
    return bytes(body), truncated


# ---------------------------------------------------------------------------
# Oversized HTML: remove bloat, keep content
# ---------------------------------------------------------------------------
import re as _re

_SCRIPT_RE = _re.compile(r"<script\b([^>]*)>(.*?)</script\s*>", _re.I | _re.S)
_STYLE_RE = _re.compile(r"<style\b[^>]*>.*?</style\s*>", _re.I | _re.S)
_SVG_RE = _re.compile(r"<svg\b[^>]*>.*?</svg\s*>", _re.I | _re.S)
_COMMENT_RE = _re.compile(r"<!--.*?-->", _re.S)
_DATA_URI_RE = _re.compile(r"""(["'(])data:[a-z0-9.+/-]+;base64,[A-Za-z0-9+/=\s]{256,}(["')])""", _re.I)
_STYLE_ATTR_RE = _re.compile(r"""\sstyle\s*=\s*("[^"]{200,}"|'[^']{200,}')""", _re.I)
_WS_RE = _re.compile(r"[ \t\r\f\v]*\n[\s]*")
_KEEP_SCRIPT_TYPES = ("application/ld+json",)
_EMBEDDED_STATE_HINTS = ("__NEXT_DATA__", "__NUXT__", "__APOLLO_STATE__", "__INITIAL_STATE__")


def compact_html(html: str, *, target_bytes: int) -> tuple[str, dict]:
    """Shrink oversized HTML without dropping what people read.

    Removed, in order, stopping once the page fits `target_bytes`: HTML comments, inline CSS,
    long inline style attributes, inline SVG icons, base64-embedded images (replaced by an
    empty data URI so the <img> stays countable), JavaScript, and finally embedded app-state
    JSON (__NEXT_DATA__ etc.). JSON-LD structured data, visible text, headings, links, image
    URLs, meta tags and forms are always kept.
    """
    stats: dict = {"original_bytes": len(html.encode("utf-8", errors="ignore")), "removed": {}}

    def size(text: str) -> int:
        return len(text.encode("utf-8", errors="ignore"))

    def apply(name: str, text: str, fn) -> str:
        if size(text) <= target_bytes:
            return text
        before = size(text)
        out = fn(text)
        removed = before - size(out)
        if removed > 0:
            stats["removed"][name] = removed
        return out

    def drop_scripts(text: str, keep_state: bool) -> str:
        def repl(m: "_re.Match[str]") -> str:
            attrs, body = m.group(1) or "", m.group(2) or ""
            if any(t in attrs.lower() for t in _KEEP_SCRIPT_TYPES):
                return m.group(0)
            if keep_state and any(h in attrs or h in body[:200] for h in _EMBEDDED_STATE_HINTS):
                return m.group(0)
            return ""

        return _SCRIPT_RE.sub(repl, text)

    out = html
    out = apply("comments", out, lambda t: _COMMENT_RE.sub("", t))
    out = apply("inline_css", out, lambda t: _STYLE_RE.sub("", t))
    out = apply("style_attributes", out, lambda t: _STYLE_ATTR_RE.sub("", t))
    out = apply("inline_svg", out, lambda t: _SVG_RE.sub("<svg></svg>", t))
    out = apply("base64_images", out, lambda t: _DATA_URI_RE.sub(r"\1data:,\2", t))
    out = apply("javascript", out, lambda t: drop_scripts(t, keep_state=True))
    out = apply("embedded_app_state", out, lambda t: drop_scripts(t, keep_state=False))
    out = apply("whitespace", out, lambda t: _WS_RE.sub("\n", t))
    stats["final_bytes"] = size(out)
    stats["fits"] = stats["final_bytes"] <= target_bytes
    return out, stats
