"""Live events for everyone looking at a world: one server-sent event stream per browser.

Anything that changes what other players see is published here: the DM's narration as it
arrives, "the adventure changed, reload it", who's online, and who's waiting for the DM.
Subscribers each get their own queue, so a slow browser never holds up the others.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable

HEARTBEAT_S = 15.0
QUEUE_SIZE = 200


@dataclass
class Subscriber:
    account_id: str
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(QUEUE_SIZE))


class EventHub:
    def __init__(self) -> None:
        self._subs: dict[str, list[Subscriber]] = defaultdict(list)

    def subscribe(self, world_id: str, account_id: str) -> Subscriber:
        sub = Subscriber(account_id)
        self._subs[world_id].append(sub)
        return sub

    def unsubscribe(self, world_id: str, sub: Subscriber) -> None:
        subs = self._subs.get(world_id, [])
        if sub in subs:
            subs.remove(sub)
        if not subs:
            self._subs.pop(world_id, None)

    def publish(self, world_id: str, kind: str, data: dict[str, Any] | None = None) -> None:
        event = {"kind": kind, "at": time.time(), **(data or {})}
        for sub in list(self._subs.get(world_id, [])):
            try:
                sub.queue.put_nowait(event)
            except asyncio.QueueFull:  # a stalled browser: drop its oldest event
                try:
                    sub.queue.get_nowait()
                    sub.queue.put_nowait(event)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass

    def watching(self, world_id: str) -> set[str]:
        return {s.account_id for s in self._subs.get(world_id, [])}

    def connected(self) -> set[str]:
        return {s.account_id for subs in self._subs.values() for s in subs}


def sse(event: dict[str, Any]) -> str:
    return f"event: {event['kind']}\ndata: {json.dumps(event)}\n\n"


async def stream(
    hub: EventHub,
    world_id: str,
    account_id: str,
    disconnected: Callable[[], Awaitable[bool]],
    on_change: Callable[[], None] = lambda: None,
    heartbeat: float = HEARTBEAT_S,
) -> AsyncIterator[str]:
    """Yield one browser's events until it goes away. ``on_change`` runs as it joins and leaves."""
    sub = hub.subscribe(world_id, account_id)
    on_change()
    try:
        yield sse({"kind": "hello", "at": time.time()})
        while True:
            try:
                event = await asyncio.wait_for(sub.queue.get(), timeout=heartbeat)
                yield sse(event)
            except asyncio.TimeoutError:
                if await disconnected():
                    break
                yield ": ping\n\n"
    finally:
        hub.unsubscribe(world_id, sub)
        on_change()
