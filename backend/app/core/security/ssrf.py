"""
Dristik AI SSRF & Network Security Guard
Enforces strict zero-trust IP filtering to prevent SSRF and crawler exploits.
"""
import ipaddress
import socket
from urllib.parse import urlparse
from typing import Tuple, Optional, List

BLOCKED_IP_NETWORKS = [
    ipaddress.ip_network("127.0.0.0/8"),       # Loopback
    ipaddress.ip_network("10.0.0.0/8"),        # Private Class A
    ipaddress.ip_network("172.16.0.0/12"),     # Private Class B
    ipaddress.ip_network("192.168.0.0/16"),    # Private Class C
    ipaddress.ip_network("169.254.0.0/16"),    # Link-Local (AWS/GCP/Azure Metadata)
    ipaddress.ip_network("100.64.0.0/10"),     # Carrier-grade NAT
    ipaddress.ip_network("224.0.0.0/4"),       # Multicast
    ipaddress.ip_network("0.0.0.0/8"),         # Broadcast/Zero
    ipaddress.ip_network("::1/128"),           # IPv6 Loopback
    ipaddress.ip_network("fc00::/7"),          # IPv6 Unique Local
    ipaddress.ip_network("fe80::/10"),         # IPv6 Link-Local
]

_NAT64 = ipaddress.ip_network("64:ff9b::/96")

BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata.google.internal",
    "169.254.169.254",
    "instance-data",
    "metadata.azure.com",
    "fd00::",
}

import time

_DNS_CACHE: dict[str, Tuple[float, Tuple[str, ...]]] = {}
_DNS_CACHE_TTL_SECONDS = 30.0
_DNS_CACHE_MAX_SIZE = 512


def _resolve_hostname_ips(hostname: str) -> Tuple[str, ...]:
    now = time.monotonic()
    cached = _DNS_CACHE.get(hostname)
    if cached and (now - cached[0]) < _DNS_CACHE_TTL_SECONDS:
        return cached[1]
    # Both families: a host with a public A record and an internal AAAA record would otherwise pass, and
    # the HTTP client may connect over IPv6.
    infos = socket.getaddrinfo(hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
    ips = tuple({item[4][0] for item in infos})
    if len(_DNS_CACHE) >= _DNS_CACHE_MAX_SIZE:
        _DNS_CACHE.clear()
    _DNS_CACHE[hostname] = (now, ips)
    return ips


_resolve_hostname_ips.cache_clear = _DNS_CACHE.clear  # type: ignore[attr-defined]


def _ip_blocked(ip_obj) -> Optional[str]:
    """Why an address is off limits, or None. Unwraps IPv4-mapped/6to4 IPv6 so ::ffff:127.0.0.1 is caught."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj in _NAT64:
        # DNS64 networks return every IPv4 host inside this prefix: judge the address it stands for.
        ip_obj = ipaddress.IPv4Address(int(ip_obj) & 0xFFFFFFFF)
    candidates = [ip_obj]
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            candidates.append(ip_obj.ipv4_mapped)
        if ip_obj.sixtofour is not None:
            candidates.append(ip_obj.sixtofour)
    for cand in candidates:
        if (cand.is_loopback or cand.is_private or cand.is_link_local or cand.is_multicast
                or cand.is_reserved or cand.is_unspecified):
            return "restricted range"
        for net in BLOCKED_IP_NETWORKS:
            if cand.version == net.version and cand in net:
                return f"restricted network {net}"
    return None


def is_safe_url(target_url: str, egress_allowlist: Optional[list[str]] = None) -> Tuple[bool, str]:
    """
    Validates that a URL is safe to fetch and does not target internal infrastructure.
    Optionally enforces tenant-specific egress domain allowlist.
    Returns (is_safe, error_message).
    """
    try:
        parsed = urlparse(target_url)
        if parsed.scheme.lower() not in ["http", "https"]:
            return False, f"Invalid scheme '{parsed.scheme}'. Only http and https are allowed."
        
        hostname = parsed.hostname
        if not hostname:
            return False, "Invalid URL: missing hostname."
        
        hostname_clean = hostname.lower().strip()
        if hostname_clean in BLOCKED_HOSTNAMES:
            return False, f"Blocked target hostname '{hostname_clean}'."

        # Tenant Egress Allowlist check (if specified)
        if egress_allowlist and "*" not in egress_allowlist:
            if not any(hostname_clean == d or hostname_clean.endswith("." + d) for d in egress_allowlist):
                return False, f"Target domain '{hostname_clean}' is not in tenant egress allowlist."

        # Check raw IP literals
        try:
            ip_obj = ipaddress.ip_address(hostname_clean)
        except ValueError:
            ip_obj = None
        if ip_obj is not None:
            why = _ip_blocked(ip_obj)
            if why:
                return False, f"Direct IP '{hostname_clean}' is in {why}."
            return True, "URL is safe"

        # Attempt to resolve hostname to IP addresses (DNS Pinning validation)
        try:
            for ip_str in _resolve_hostname_ips(hostname_clean):
                why = _ip_blocked(ipaddress.ip_address(ip_str.split("%", 1)[0]))
                if why:
                    return False, f"Resolved IP '{ip_str}' is within {why}."
        except socket.gaierror:
            return False, f"DNS resolution failed for hostname '{hostname_clean}' (fail-closed SSRF policy)."

        return True, "URL is safe"
    except Exception as e:
        return False, f"SSRF validation error: {str(e)}"


