"""Who gets the GPU next.

One graphics card serves every adventure in every world. LM Studio (0.4 and later) can
answer several requests to the same loaded model at once, so up to ``slots`` generations
run side by side, as long as they want the same model; a request for the other model
waits until the card is free, because loading it unloads the first. Requests are served
strictly in the order they arrived, so one busy party can't starve another player.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class GpuGate:
    def __init__(self, slots: int = 1):
        self.slots = max(1, int(slots))
        self.model: str | None = None
        self.active = 0
        self._queue: deque[tuple[str, asyncio.Future[None]]] = deque()

    def locked(self) -> bool:
        """Is anything running or waiting?"""
        return self.active > 0 or any(not f.cancelled() for _, f in self._queue)

    def waiting(self) -> int:
        return sum(1 for _, f in self._queue if not f.done())

    def _admit(self) -> None:
        while self._queue:
            model, fut = self._queue[0]
            if fut.done():  # given up on while waiting
                self._queue.popleft()
                continue
            if self.active < self.slots and (self.active == 0 or model == self.model):
                self._queue.popleft()
                self.active += 1
                self.model = model
                fut.set_result(None)
                continue
            break

    def _release(self) -> None:
        self.active -= 1
        self._admit()

    @asynccontextmanager
    async def use(self, model: str) -> AsyncIterator[None]:
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._queue.append((model, fut))
        self._admit()
        try:
            await fut
        except asyncio.CancelledError:
            if fut.done() and not fut.cancelled():
                self._release()
            raise
        try:
            yield
        finally:
            self._release()
