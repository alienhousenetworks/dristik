"""Scheduler work for the studio: scheduled publications, due follow-up drafts, publication re-verification."""
from __future__ import annotations

import asyncio
import logging
from typing import Dict

logger = logging.getLogger(__name__)


async def tick() -> Dict[str, int]:
    from app.geo_studio import content, outreach

    out = {"published": 0, "follow_ups_drafted": 0, "reverified": 0}
    try:
        out["published"] = await content.run_due_publishes()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Scheduled publishing failed: %s", exc)
    try:
        out["follow_ups_drafted"] = await asyncio.to_thread(outreach.prepare_follow_ups)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Follow-up drafting failed: %s", exc)
    try:
        out["reverified"] = await outreach.reverify_published()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Publication re-verification failed: %s", exc)
    return out
