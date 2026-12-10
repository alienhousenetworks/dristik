"""AI engines a pitch can use: every supported engine, and whether it is configured for the organisation."""
from __future__ import annotations

from typing import Any, Dict, List, Optional


def configured_ids(org: Optional[str] = None) -> set:
    from app.geo.adapters.registry import get_configured_adapters

    return {a.engine_id.lower() for a in get_configured_adapters(org_id=org)}


def known_engines(org: Optional[str] = None) -> List[Dict[str, Any]]:
    from app.geo.adapters.registry import get_all_adapters

    configured = configured_ids(org)
    return [{"id": a.engine_id.lower(), "name": getattr(a, "display_name", a.engine_id), "configured": a.engine_id.lower() in configured}
            for a in get_all_adapters()]
