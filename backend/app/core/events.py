from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from collections.abc import AsyncGenerator
from typing import Any

import redis.asyncio as aioredis

from app.core.config import get_settings

_local_subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)


async def publish_task_event(task_id: str, payload: dict[str, Any]) -> None:
    """Publish task progress/state event to Redis Pub/Sub (or in-memory bus when Redis is unset)."""
    settings = get_settings()
    if settings.redis_url:
        client = aioredis.from_url(settings.redis_url, decode_responses=True)
        try:
            encoded = json.dumps(payload, ensure_ascii=False)
            await client.publish(f"studio:task:{task_id}", encoded)
            await client.publish("studio:tasks:all", encoded)
        finally:
            await client.aclose()
        return

    for q in list(_local_subscribers.get(task_id, ())):
        q.put_nowait(payload)
    for q in list(_local_subscribers.get("*", ())):
        q.put_nowait(payload)


async def subscribe_task_events(task_id: str) -> AsyncGenerator[dict[str, Any], None]:
    """Yield live task update dicts for SSE streaming."""
    settings = get_settings()
    if settings.redis_url:
        client = aioredis.from_url(settings.redis_url, decode_responses=True)
        pubsub = client.pubsub()
        channel = "studio:tasks:all" if task_id == "*" else f"studio:task:{task_id}"
        await pubsub.subscribe(channel)
        try:
            while True:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=10.0)
                if msg and msg.get("data"):
                    yield json.loads(msg["data"])
                else:
                    yield {"type": "ping"}
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()
            await client.aclose()
        return

    q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    _local_subscribers[task_id].add(q)
    try:
        while True:
            try:
                item = await asyncio.wait_for(q.get(), timeout=10.0)
                yield item
            except TimeoutError:
                yield {"type": "ping"}
    finally:
        _local_subscribers[task_id].discard(q)
