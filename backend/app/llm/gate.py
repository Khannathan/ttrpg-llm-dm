"""Who gets the GPU next.

One graphics card serves every adventure in every world. LM Studio (0.4 and later) can
answer several requests to the same loaded model at once, so up to ``slots`` generations
run side by side, as long as they want the same model; a request for the other model
waits until the card is free, because loading it unloads the first. Requests are served
in the order they arrived, so one busy party can't starve another player, with one
exception: live play goes first. A request made inside ``background()`` (the journal, lazy
card names, art, continents built during play) waits while any live request is queued.

``budget(n)`` caps the reply tokens of the requests made inside it (a short scene needs
far fewer than a full turn), when the model isn't thinking.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar

LIVE, BACKGROUND = 0, 1
PRIORITY: ContextVar[int] = ContextVar("llm_priority", default=LIVE)
BUDGET: ContextVar[int | None] = ContextVar("llm_budget", default=None)


@contextmanager
def background() -> Iterator[None]:
    """Model calls made in here wait for live play to be served first."""
    token = PRIORITY.set(BACKGROUND)
    try:
        yield
    finally:
        PRIORITY.reset(token)


@contextmanager
def budget(tokens: int) -> Iterator[None]:
    """Model calls made in here reply in at most ``tokens`` (when not thinking)."""
    token = BUDGET.set(int(tokens))
    try:
        yield
    finally:
        BUDGET.reset(token)


class GpuGate:
    def __init__(self, slots: int = 1):
        self.slots = max(1, int(slots))
        self.model: str | None = None
        self.active = 0
        self._queue: deque[tuple[str, asyncio.Future[None], int]] = deque()

    def locked(self) -> bool:
        """Is anything running or waiting?"""
        return self.active > 0 or any(not f.cancelled() for _, f, _ in self._queue)

    def waiting(self, priority: int | None = None) -> int:
        return sum(1 for _, f, p in self._queue if not f.done() and (priority is None or p == priority))

    def _next(self) -> tuple[str, asyncio.Future[None], int] | None:
        """The request to serve next: the oldest live one, else the oldest in the background."""
        while self._queue and self._queue[0][1].done():  # given up on while waiting
            self._queue.popleft()
        live = next((e for e in self._queue if e[2] == LIVE and not e[1].done()), None)
        return live or next((e for e in self._queue if not e[1].done()), None)

    def _admit(self) -> None:
        while True:
            entry = self._next()
            if entry is None:
                return
            model, fut, _ = entry
            if self.active < self.slots and (self.active == 0 or model == self.model):
                self._queue.remove(entry)
                self.active += 1
                self.model = model
                fut.set_result(None)
                continue
            return

    def _release(self) -> None:
        self.active -= 1
        self._admit()

    @asynccontextmanager
    async def use(self, model: str, priority: int | None = None) -> AsyncIterator[None]:
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._queue.append((model, fut, PRIORITY.get() if priority is None else priority))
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
