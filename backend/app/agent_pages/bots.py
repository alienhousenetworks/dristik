"""AI crawler identification and verification.

A user agent is only a claim. A bot is VERIFIED when the request IP is inside the ranges its operator
publishes, or when reverse DNS gives a host under the operator's domain and the forward lookup of that
host returns the same IP. Operators that publish neither are UNVERIFIABLE: by default they are not
served, unless the customer opts in or adds the operator's ranges themselves (``custom_ranges``).
"""
from __future__ import annotations

from app.core.security.safe_http import safe_async_client
import asyncio
import ipaddress
import socket
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import httpx

BOTS: List[Dict[str, Any]] = [
    {"token": "GPTBot", "operator": "OpenAI", "purpose": "training", "ranges": ["https://openai.com/gptbot.json"]},
    {"token": "OAI-SearchBot", "operator": "OpenAI", "purpose": "search", "ranges": ["https://openai.com/searchbot.json"]},
    {"token": "ChatGPT-User", "operator": "OpenAI", "purpose": "user_fetch", "ranges": ["https://openai.com/chatgpt-user.json"]},
    {"token": "PerplexityBot", "operator": "Perplexity", "purpose": "search", "ranges": ["https://www.perplexity.ai/perplexitybot.json"]},
    {"token": "Perplexity-User", "operator": "Perplexity", "purpose": "user_fetch", "ranges": ["https://www.perplexity.ai/perplexity-user.json"]},
    {"token": "Googlebot", "operator": "Google", "purpose": "search",
     "ranges": ["https://developers.google.com/static/crawling/ipranges/common-crawlers.json"], "rdns": ["googlebot.com", "google.com"]},
    {"token": "Google-CloudVertexBot", "operator": "Google", "purpose": "user_fetch", "rdns": ["google.com", "googlebot.com"]},
    {"token": "bingbot", "operator": "Microsoft", "purpose": "search", "ranges": ["https://www.bing.com/toolbox/bingbot.json"],
     "rdns": ["search.msn.com"]},
    {"token": "Applebot-Extended", "operator": "Apple", "purpose": "training", "rdns": ["applebot.apple.com"]},
    {"token": "Applebot", "operator": "Apple", "purpose": "search", "rdns": ["applebot.apple.com"]},
    {"token": "Amazonbot", "operator": "Amazon", "purpose": "search", "rdns": ["crawl.amazonbot.amazon"]},
    {"token": "ClaudeBot", "operator": "Anthropic", "purpose": "training"},
    {"token": "Claude-SearchBot", "operator": "Anthropic", "purpose": "search"},
    {"token": "Claude-User", "operator": "Anthropic", "purpose": "user_fetch"},
    {"token": "DuckAssistBot", "operator": "DuckDuckGo", "purpose": "user_fetch"},
    {"token": "MistralAI-User", "operator": "Mistral", "purpose": "user_fetch"},
    {"token": "Meta-ExternalAgent", "operator": "Meta", "purpose": "training"},
    {"token": "Meta-ExternalFetcher", "operator": "Meta", "purpose": "user_fetch"},
    {"token": "Bytespider", "operator": "ByteDance", "purpose": "training"},
    {"token": "CCBot", "operator": "Common Crawl", "purpose": "training"},
    {"token": "cohere-ai", "operator": "Cohere", "purpose": "training"},
]
_ORDERED = sorted(BOTS, key=lambda b: -len(b["token"]))
RANGE_TTL = 12 * 3600
DNS_TTL = 3600

VERIFIED, FAILED, UNVERIFIABLE, ERROR, PROBE = "verified", "failed", "unverifiable", "error", "probe"


def identify(user_agent: Optional[str]) -> Optional[Dict[str, Any]]:
    ua = (user_agent or "").lower()
    for b in _ORDERED:
        if b["token"].lower() in ua:
            return b
    return None


def method(bot: Dict[str, Any], custom: Optional[List[str]] = None) -> str:
    if custom:
        return "customer-supplied IP ranges"
    parts = (["published IP ranges"] if bot.get("ranges") else []) + (["reverse + forward DNS"] if bot.get("rdns") else [])
    return " or ".join(parts) or "none published"


def public() -> List[Dict[str, Any]]:
    return [{**b, "verification_method": method(b), "verifiable": bool(b.get("ranges") or b.get("rdns"))} for b in BOTS]


def ua_pattern() -> str:
    """Case-insensitive alternation used by the edge scripts to pick requests worth asking about."""
    return "|".join(b["token"].replace("-", "\\-") for b in _ORDERED)


# ------------------------------------------------------------------------------ published ranges
_ranges: Dict[str, Tuple[float, List[Any]]] = {}
FetchJson = Callable[[str], Awaitable[Any]]


async def _http_json(url: str) -> Any:
    async with safe_async_client(timeout=10, follow_redirects=True, headers={"User-Agent": "DristikAgentPages/1.0"}) as c:
        r = await c.get(url)
        r.raise_for_status()
        return r.json()


def _networks(data: Any) -> List[Any]:
    out = []
    for p in (data or {}).get("prefixes") or []:
        cidr = p.get("ipv4Prefix") or p.get("ipv6Prefix")
        try:
            out.append(ipaddress.ip_network(cidr, strict=False))
        except (TypeError, ValueError):
            continue
    return out


async def ranges(url: str, fetch: Optional[FetchJson] = None) -> Optional[List[Any]]:
    hit = _ranges.get(url)
    if hit and time.time() - hit[0] < RANGE_TTL:
        return hit[1]
    try:
        nets = _networks(await (fetch or _http_json)(url))
        if nets:
            _ranges[url] = (time.time(), nets)
            return nets
    except Exception:  # noqa: BLE001 - a stale list beats no verification
        pass
    return hit[1] if hit else None


# ------------------------------------------------------------------------------ reverse + forward DNS
DNS_CACHE = 10_000
_dns: Dict[str, Tuple[float, Optional[str], List[str]]] = {}


def _lookup(ip: str) -> Tuple[Optional[str], List[str]]:
    try:
        host = socket.gethostbyaddr(ip)[0].lower().rstrip(".")
    except OSError:
        return None, []
    try:
        fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
        addrs = sorted({a[4][0] for a in socket.getaddrinfo(host, None, fam)})
    except OSError:
        addrs = []
    return host, addrs


Resolver = Callable[[str], Tuple[Optional[str], List[str]]]
resolver: Resolver = _lookup


async def _rdns(ip: str) -> Tuple[Optional[str], List[str]]:
    hit = _dns.get(ip)
    if hit and time.time() - hit[0] < DNS_TTL:
        return hit[1], hit[2]
    host, addrs = await asyncio.get_running_loop().run_in_executor(None, resolver, ip)
    if len(_dns) >= DNS_CACHE:  # keyed by visitor IP, so it must not grow with traffic
        _dns.clear()
    _dns[ip] = (time.time(), host, addrs)
    return host, addrs


async def verify(bot: Dict[str, Any], ip: Optional[str], custom: Optional[List[str]] = None,
                 fetch: Optional[FetchJson] = None) -> Dict[str, Any]:
    try:
        addr = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return {"status": FAILED, "method": method(bot, custom), "detail": "No valid client IP was passed by the edge."}
    if custom:
        nets = []
        for c in custom:
            try:
                nets.append(ipaddress.ip_network(c, strict=False))
            except ValueError:
                continue
        ok = any(addr in n for n in nets)
        return {"status": VERIFIED if ok else FAILED, "method": method(bot, custom),
                "detail": f"{ip} {'is' if ok else 'is not'} in the {len(nets)} customer-supplied ranges."}
    if not bot.get("ranges") and not bot.get("rdns"):
        return {"status": UNVERIFIABLE, "method": "none published", "detail": f"{bot['operator']} publishes no IP ranges or DNS names for {bot['token']}."}
    errors = []
    for url in bot.get("ranges") or []:
        nets = await ranges(url, fetch)
        if nets is None:
            errors.append(f"could not load {url}")
            continue
        if any(addr in n for n in nets):
            return {"status": VERIFIED, "method": "published IP ranges", "detail": f"{ip} is in {url}."}
    if bot.get("rdns"):
        host, addrs = await _rdns(str(addr))
        if host and any(host == d or host.endswith("." + d) for d in bot["rdns"]):
            if str(addr) in addrs:
                return {"status": VERIFIED, "method": "reverse + forward DNS", "detail": f"{ip} → {host} → {ip}."}
            return {"status": FAILED, "method": "reverse + forward DNS", "detail": f"{host} does not resolve back to {ip}."}
        if host is None and errors:
            return {"status": ERROR, "method": method(bot), "detail": "; ".join(errors) + "; no reverse DNS."}
        return {"status": FAILED, "method": method(bot), "detail": f"{ip} reverses to {host or 'nothing'}, not {' / '.join(bot['rdns'])}."}
    if errors:
        return {"status": ERROR, "method": method(bot), "detail": "; ".join(errors)}
    return {"status": FAILED, "method": "published IP ranges", "detail": f"{ip} is not in {bot['operator']}'s published ranges."}
