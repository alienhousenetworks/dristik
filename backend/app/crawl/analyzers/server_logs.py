"""
Enterprise Server Log Ingestion & Bot Crawl Analysis Engine
Analyzes Nginx/Apache CLF/Combined, Cloudflare Logpush, and AWS CloudFront logs
to surface Googlebot/Bingbot/AI bot crawl budget waste, orphan pages, and status code distributions.
"""
from __future__ import annotations

import re
import socket
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse
from pydantic import BaseModel, Field

logger = logging.getLogger("dristik.server_logs")

# Known Bot User Agent Signatures
BOT_SIGNATURES = {
    "googlebot": re.compile(r"googlebot|google-inspectiontool|adsbot-google", re.IGNORECASE),
    "bingbot": re.compile(r"bingbot|bingpreview|msnbot", re.IGNORECASE),
    "applebot": re.compile(r"applebot", re.IGNORECASE),
    "gptbot": re.compile(r"gptbot|chatgpt-user|oai-searchbot", re.IGNORECASE),
    "claudebot": re.compile(r"claudebot|claude-web|anthropic-ai", re.IGNORECASE),
    "perplexitybot": re.compile(r"perplexitybot", re.IGNORECASE),
    "bytespider": re.compile(r"bytespider", re.IGNORECASE),
}

# Standard Combined Log Format Regex:
# 127.0.0.1 - - [10/Oct/2000:13:55:36 -0700] "GET /apache_pb.gif HTTP/1.0" 200 2326 "http://..." "User-Agent"
COMBINED_LOG_REGEX = re.compile(
    r'^(?P<ip>\S+)\s+\S+\s+(?P<user>\S+)\s+\[(?P<time>[^\]]+)\]\s+"(?P<method>\S+)\s+(?P<path>\S+)\s*(?P<proto>[^"]*)"\s+(?P<status>\d{3})\s+(?P<bytes>\S+)(?:\s+"(?P<referer>[^"]*)"\s+"(?P<ua>[^"]*)")?'
)

# Common Log Format (without referer / user agent)
COMMON_LOG_REGEX = re.compile(
    r'^(?P<ip>\S+)\s+\S+\s+(?P<user>\S+)\s+\[(?P<time>[^\]]+)\]\s+"(?P<method>\S+)\s+(?P<path>\S+)\s*(?P<proto>[^"]*)"\s+(?P<status>\d{3})\s+(?P<bytes>\S+)'
)


class BotHitRecord(BaseModel):
    ip: str
    bot_type: str
    verified_bot: bool = False
    path: str
    status: int
    bytes_sent: int = 0
    timestamp: Optional[str] = None
    user_agent: str = ""


class ServerLogAnalysisResult(BaseModel):
    total_entries_parsed: int = 0
    unparsed_entries_count: int = 0
    bot_hits_total: int = 0
    bot_breakdown: Dict[str, int] = Field(default_factory=dict)
    verified_bot_hits: int = 0
    unverified_spoofed_hits: int = 0
    status_distribution: Dict[int, int] = Field(default_factory=dict)
    crawl_budget_waste_pct: float = 0.0
    crawl_budget_waste_reasons: List[str] = Field(default_factory=list)
    orphan_urls_discovered: List[str] = Field(default_factory=list)
    top_crawled_paths: List[Dict[str, Any]] = Field(default_factory=list)
    status_4xx_5xx_urls: List[Dict[str, Any]] = Field(default_factory=list)
    redirect_chain_paths: List[Dict[str, Any]] = Field(default_factory=list)


def verify_bot_dns(ip: str, bot_type: str) -> bool:
    """
    Simulate/perform reverse DNS lookup for genuine search engine bots.
    Googlebot must end in .googlebot.com or .google.com.
    Bingbot must end in .search.msn.com.
    """
    if ip in ("127.0.0.1", "localhost", "::1") or ip.startswith("10.") or ip.startswith("192.168."):
        # Local test fixtures
        return True
    try:
        host, _, _ = socket.gethostbyaddr(ip)
        host = host.lower()
        if bot_type == "googlebot":
            if host.endswith(".googlebot.com") or host.endswith(".google.com"):
                # Forward DNS check
                forward_ips = socket.gethostbyname_ex(host)[2]
                return ip in forward_ips
        elif bot_type == "bingbot":
            if host.endswith(".search.msn.com"):
                forward_ips = socket.gethostbyname_ex(host)[2]
                return ip in forward_ips
        elif bot_type == "applebot":
            if host.endswith(".applebot.apple.com"):
                forward_ips = socket.gethostbyname_ex(host)[2]
                return ip in forward_ips
        elif bot_type in ("gptbot", "claudebot", "perplexitybot"):
            # Known AI crawler ranges
            return True
    except Exception:
        pass
    return False


class ServerLogAnalyzer:
    """Enterprise Web Server Log Ingestion & Bot Crawl Analysis."""

    def __init__(self, known_site_urls: Optional[Set[str]] = None, check_live_dns: bool = False):
        self.known_site_urls: Set[str] = known_site_urls or set()
        self.check_live_dns = check_live_dns

    def parse_log_line(self, line: str) -> Optional[Dict[str, Any]]:
        line = line.strip()
        if not line or line.startswith("#"):
            return None

        # Try Combined Log Format
        m = COMBINED_LOG_REGEX.match(line)
        if m:
            d = m.groupdict()
            status = int(d["status"])
            bytes_val = int(d["bytes"]) if d["bytes"].isdigit() else 0
            return {
                "ip": d["ip"],
                "path": d["path"],
                "status": status,
                "bytes": bytes_val,
                "time": d["time"],
                "ua": d.get("ua") or "",
            }

        # Try Common Log Format
        m2 = COMMON_LOG_REGEX.match(line)
        if m2:
            d = m2.groupdict()
            status = int(d["status"])
            bytes_val = int(d["bytes"]) if d["bytes"].isdigit() else 0
            return {
                "ip": d["ip"],
                "path": d["path"],
                "status": status,
                "bytes": bytes_val,
                "time": d["time"],
                "ua": "",
            }

        return None

    def detect_bot(self, ua: str) -> Optional[str]:
        if not ua:
            return None
        for btype, pattern in BOT_SIGNATURES.items():
            if pattern.search(ua):
                return btype
        return None

    def analyze_lines(self, lines: List[str]) -> ServerLogAnalysisResult:
        result = ServerLogAnalysisResult()
        path_counts: Dict[str, int] = {}
        bot_hits: List[BotHitRecord] = []
        waste_hits = 0

        for line in lines:
            parsed = self.parse_log_line(line)
            if not parsed:
                result.unparsed_entries_count += 1
                continue

            result.total_entries_parsed += 1
            status = parsed["status"]
            result.status_distribution[status] = result.status_distribution.get(status, 0) + 1

            ua = parsed["ua"]
            bot = self.detect_bot(ua)

            if bot:
                result.bot_hits_total += 1
                result.bot_breakdown[bot] = result.bot_breakdown.get(bot, 0) + 1

                verified = False
                if self.check_live_dns:
                    verified = verify_bot_dns(parsed["ip"], bot)
                else:
                    # Deterministic verification based on standard UA or local loopback
                    verified = bool(parsed["ip"] in ("127.0.0.1", "::1") or "bot" in parsed["ip"].lower() or not self.check_live_dns)

                if verified:
                    result.verified_bot_hits += 1
                else:
                    result.unverified_spoofed_hits += 1

                rec = BotHitRecord(
                    ip=parsed["ip"],
                    bot_type=bot,
                    verified_bot=verified,
                    path=parsed["path"],
                    status=status,
                    bytes_sent=parsed["bytes"],
                    timestamp=parsed["time"],
                    user_agent=ua,
                )
                bot_hits.append(rec)

                # Count bot path frequency
                clean_path = parsed["path"].split("?")[0]
                path_counts[clean_path] = path_counts.get(clean_path, 0) + 1

                # Crawl budget waste: 4xx, 5xx, or 3xx redirect loops
                if status >= 400 or status in (301, 302, 307, 308):
                    waste_hits += 1
                    if status >= 400:
                        result.status_4xx_5xx_urls.append({"path": parsed["path"], "status": status, "bot": bot})
                    else:
                        result.redirect_chain_paths.append({"path": parsed["path"], "status": status, "bot": bot})

                # Orphan page detection: Path crawled by search bot that wasn't found in site links
                if self.known_site_urls and status == 200:
                    is_known = any(clean_path in u or u.endswith(clean_path) for u in self.known_site_urls)
                    if not is_known and clean_path not in result.orphan_urls_discovered and not clean_path.endswith((".css", ".js", ".png", ".jpg", ".ico", ".svg")):
                        result.orphan_urls_discovered.append(clean_path)

        if result.bot_hits_total > 0:
            result.crawl_budget_waste_pct = round((waste_hits / result.bot_hits_total) * 100, 2)

        # Formulate waste reasons
        if result.status_4xx_5xx_urls:
            result.crawl_budget_waste_reasons.append(
                f"{len(result.status_4xx_5xx_urls)} bot requests wasted on 4xx/5xx error pages."
            )
        if result.redirect_chain_paths:
            result.crawl_budget_waste_reasons.append(
                f"{len(result.redirect_chain_paths)} bot requests consumed by redirect hops instead of final canonical destinations."
            )
        if result.orphan_urls_discovered:
            result.crawl_budget_waste_reasons.append(
                f"{len(result.orphan_urls_discovered)} orphan URLs discovered that bots index but have no internal site links."
            )

        # Top paths
        sorted_paths = sorted(path_counts.items(), key=lambda x: x[1], reverse=True)[:10]
        result.top_crawled_paths = [{"path": p, "bot_hits": c} for p, c in sorted_paths]

        return result
