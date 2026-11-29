"""Cross-worker live progress events over Redis pub/sub.

Each API worker keeps its own SSE subscribers. When REDIS_URL is configured, every progress event is
also published to Redis and every worker relays events from other workers to its local subscribers,
so a browser connected to any worker sees an audit running on any other worker in real time.

Without Redis this is a no-op: the SSE stream's heartbeat still reads persisted progress from the
database every 12 seconds, so multi-worker deployments degrade to periodic updates instead of breaking.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional

from app.orchestration.pipeline_state_store import WORKER_ID

logger = logging.getLogger("dristik.event_bridge")
CHANNEL_PREFIX = "dristik:events:"


class RedisEventBridge:
    def __init__(self) -> None:
        self._pub: Any = None
        self._pub_failed = False
        self._listener: Optional[asyncio.Task] = None

    def _redis_url(self) -> Optional[str]:
        from app.core.config import settings
        return getattr(settings, "REDIS_URL", None) or None

    def _publisher(self):
        if self._pub_failed or not self._redis_url():
            return None
        if self._pub is None:
            try:
                import redis
                self._pub = redis.Redis.from_url(self._redis_url(), decode_responses=True, socket_timeout=1.0)
            except Exception as exc:
                logger.warning("Redis event publisher unavailable: %s", exc)
                self._pub_failed = True
                return None
        return self._pub

    def publish(self, analysis_id: str, event: Dict[str, Any]) -> None:
        pub = self._publisher()
        if pub is None:
            return
        try:
            pub.publish(CHANNEL_PREFIX + analysis_id, json.dumps({"origin": WORKER_ID, "event": event}, default=str))
        except Exception as exc:
            logger.debug("Redis event publish failed for %s: %s", analysis_id, exc)

    def ensure_listener(self, orchestrator: Any) -> None:
        """Start one relay task per worker the first time a browser subscribes."""
        if not self._redis_url() or (self._listener is not None and not self._listener.done()):
            return
        try:
            self._listener = asyncio.get_running_loop().create_task(self._listen(orchestrator), name="redis-event-bridge")
        except RuntimeError:
            return

    async def _listen(self, orchestrator: Any) -> None:
        try:
            import redis.asyncio as aioredis
        except Exception as exc:
            logger.warning("redis.asyncio unavailable; cross-worker events use database heartbeats: %s", exc)
            return
        while True:
            try:
                client = aioredis.Redis.from_url(self._redis_url(), decode_responses=True)
                pubsub = client.pubsub()
                await pubsub.psubscribe(CHANNEL_PREFIX + "*")
                async for message in pubsub.listen():
                    if message.get("type") != "pmessage":
                        continue
                    try:
                        body = json.loads(message["data"])
                    except (TypeError, ValueError):
                        continue
                    if body.get("origin") == WORKER_ID:
                        continue  # already delivered locally
                    analysis_id = str(message["channel"])[len(CHANNEL_PREFIX):]
                    if orchestrator.event_subscribers.get(analysis_id):
                        orchestrator._publish_event(analysis_id, body.get("event") or {}, from_bridge=True)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Redis event bridge disconnected; retrying in 5s: %s", exc)
                await asyncio.sleep(5)


event_bridge = RedisEventBridge()
