"""Hostname normalisation for the project registry.

Registered domains and competitors are later crawled and sent to paid providers, so the registry
accepts public DNS names only: no IP literals, no localhost, no internal suffixes, no ports, paths
or credentials.
"""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_TLD = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")
_BLOCKED_SUFFIXES = (
    ".local", ".localhost", ".internal", ".intranet", ".lan", ".home", ".corp", ".test",
    ".invalid", ".example", ".onion", ".arpa",
)


class InvalidHostname(ValueError):
    pass


def normalize_hostname(raw: str) -> str:
    """Return the bare lowercase public hostname (``www.`` removed) or raise ``InvalidHostname``."""
    text = (raw or "").strip().lower()
    if not text:
        raise InvalidHostname("Enter a domain, for example example.com.")
    if "://" not in text:
        text = "http://" + text
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise InvalidHostname("That is not a valid domain.") from exc
    if parts.username or parts.password:
        raise InvalidHostname("Domains cannot contain credentials.")
    host = (parts.hostname or "").rstrip(".")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise InvalidHostname("That is not a valid domain.") from exc
    if host.startswith("www."):
        host = host[4:]
    if not host:
        raise InvalidHostname("That is not a valid domain.")
    try:
        ipaddress.ip_address(host.strip("[]"))
        raise InvalidHostname("Register a domain name, not an IP address.")
    except ValueError:
        pass
    if host == "localhost" or any(host.endswith(s) for s in _BLOCKED_SUFFIXES):
        raise InvalidHostname("Internal or reserved hostnames cannot be registered.")
    labels = host.split(".")
    if len(labels) < 2 or len(host) > 253:
        raise InvalidHostname("Enter a full domain such as example.com.")
    if not all(_LABEL.match(label) for label in labels) or not _TLD.match(labels[-1]):
        raise InvalidHostname("That is not a valid domain.")
    return host


def registrable_root(host: str) -> str:
    """Best-effort registrable domain (last two labels, three for common second-level ccTLDs)."""
    labels = host.split(".")
    if len(labels) >= 3 and labels[-2] in {"co", "com", "org", "net", "ac", "gov", "edu"} and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])
