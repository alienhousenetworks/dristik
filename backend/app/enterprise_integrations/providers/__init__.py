"""Provider connectors. Importing a module registers it with the framework."""
from __future__ import annotations

import hashlib
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlsplit


def touch(url: Optional[str], referrer: Optional[str], source_hint: Optional[str] = None) -> Dict[str, Any]:
    """Normalise a first touch (landing URL + referrer) into Dristik's unified attribution fields."""
    from app.bi.sources import channel, page_label
    from app.geo.attribution import classify_ai_referral

    q = parse_qs(urlsplit(url or "").query) if url else {}
    utm = {k: (q.get(f"utm_{k}") or [None])[0] for k in ("source", "medium", "campaign")}
    platform, _status, _conf = classify_ai_referral(http_referrer=referrer, utm_source=utm["source"], utm_medium=utm["medium"], landing_page=url)
    ch = channel(referrer, utm["source"], utm["medium"], platform)
    if ch == "direct" and source_hint:
        ch = source_hint
    return {"landing_page": page_label(url) if url else None, "referrer_host": (urlsplit(referrer).hostname if referrer else None),
            "ai_engine": platform, "channel": ch, "campaign": utm["campaign"]}


def email_hash(email: Optional[str]) -> Dict[str, Optional[str]]:
    """Contacts are stored pseudonymised: a hash for matching and the domain for company matching, never the address."""
    e = (email or "").strip().lower()
    if "@" not in e:
        return {"email_sha256": None, "email_domain": None}
    return {"email_sha256": hashlib.sha256(e.encode()).hexdigest(), "email_domain": e.split("@", 1)[1]}


def day(ts: Any) -> Optional[str]:
    if ts in (None, ""):
        return None
    s = str(ts)
    if s.isdigit() and len(s) >= 12:  # epoch milliseconds
        from datetime import datetime, timezone

        return datetime.fromtimestamp(int(s) / 1000, tz=timezone.utc).isoformat(timespec="seconds")
    return s


def num(v: Any) -> Optional[float]:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None
