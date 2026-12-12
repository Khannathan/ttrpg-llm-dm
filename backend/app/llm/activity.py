"""What the models are doing right now, for the in-game "World builder" panel.

Every model request is noted here while it waits in line and while it runs, with a
plain-words label of what it is for and the world it is for. The last few finished
requests are kept too, so the panel can show what was just done.

Labels: a caller that knows best says so with ``doing("Shaping Vael: its peoples")``;
otherwise the label comes from the request's job and answer shape (``StorySummary`` ->
"Writing the journal"). The world comes from ``in_world(world_id)``, set by the request
middleware for ``/api/worlds/<id>/...`` and by the background workers.
"""

from __future__ import annotations

import itertools
import re
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from typing import Any

WHAT: ContextVar[str | None] = ContextVar("llm_what", default=None)
WORLD: ContextVar[str] = ContextVar("llm_world", default="")

RECENT = 12  # finished requests kept

# Answer shapes with a better name than their split-up class name.
SHAPES = {
    "DMTurn": "Answering your turn",
    "PartyTurn": "Answering the party's turn",
    "Outcome": "Telling how an action turned out",
    "PartyOutcome": "Telling how the party's action turned out",
    "Scene": "Setting a scene",
    "RoundLine": "Narrating a fight round",
    "Aftermath": "Telling how a fight ended",
    "PartyAftermath": "Telling how the party's fight ended",
    "StorySummary": "Writing the journal",
    "CampScene": "Writing a camp scene",
    "Drawing": "Drawing a picture",
    "GrindNames": "Naming grind spots",
    "BossNames": "Naming world bosses",
}
JOBS = {
    "worldgen": "World building",
    "play": "Story",
    "drafts": "Drafting",
    "names": "Naming",
    "art": "Art",
    "review": "World review",
}


def words(name: str) -> str:
    """``RegionBatch`` -> "region batch"."""
    return " ".join(re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", name)).lower() or name


def label(job: str, shape: str | None) -> str:
    what = WHAT.get()
    if what:
        return what
    if shape and shape in SHAPES:
        return SHAPES[shape]
    head = JOBS.get(job, job.capitalize() if job else "Model")
    if not shape:
        return f"{head}: writing text" if job != "play" else "Narrating the story"
    return f"{head}: {words(shape)}"


@contextmanager
def doing(what: str) -> Iterator[None]:
    """Model calls made in here show as ``what`` in the World builder panel."""
    token = WHAT.set(what)
    try:
        yield
    finally:
        WHAT.reset(token)


@contextmanager
def in_world(world_id: str) -> Iterator[None]:
    """Model calls made in here are counted as this world's."""
    token = WORLD.set(world_id or "")
    try:
        yield
    finally:
        WORLD.reset(token)


@dataclass
class Request:
    id: int
    what: str
    role: str
    model: str
    job: str
    world: str
    background: bool
    status: str = "waiting"  # waiting | running | done | failed
    queued_at: float = 0.0
    started_at: float | None = None
    ended_at: float | None = None

    def start(self) -> None:
        if self.status == "waiting":
            self.status = "running"
            self.started_at = time.time()

    def view(self, now: float) -> dict[str, Any]:
        out = asdict(self)
        out["waited_s"] = round((self.started_at or self.ended_at or now) - self.queued_at, 1)
        out["ran_s"] = round((self.ended_at or now) - self.started_at, 1) if self.started_at else 0.0
        return out


class Tracker:
    """Every request in flight, in the order they were asked for, plus the last few done."""

    def __init__(self) -> None:
        self.live: dict[int, Request] = {}
        self.recent: deque[Request] = deque(maxlen=RECENT)
        self._ids = itertools.count(1)

    @contextmanager
    def request(self, role: str, model: str, job: str, shape: str | None = None) -> Iterator[Request]:
        from app.llm.gate import BACKGROUND, PRIORITY

        r = Request(
            id=next(self._ids),
            what=label(job, shape),
            role=role,
            model=model,
            job=job,
            world=WORLD.get(),
            background=PRIORITY.get() == BACKGROUND,
            queued_at=time.time(),
        )
        self.live[r.id] = r
        ok = False
        try:
            yield r
            ok = True
        finally:
            self.live.pop(r.id, None)
            r.ended_at = time.time()
            r.status = "done" if ok else "failed"
            self.recent.append(r)

    def snapshot(self, world_id: str | None = None) -> dict[str, Any]:
        """Requests for this world (and ones for no world in particular) in full; others
        only counted, so a player never sees what another world is about."""
        now = time.time()
        mine = lambda r: world_id is None or r.world in ("", world_id)  # noqa: E731
        live = sorted(self.live.values(), key=lambda r: r.queued_at)
        return {
            "running": [r.view(now) for r in live if r.status == "running" and mine(r)],
            "waiting": [r.view(now) for r in live if r.status == "waiting" and mine(r)],
            "elsewhere": sum(1 for r in live if not mine(r)),
            "recent": [r.view(now) for r in reversed(self.recent) if mine(r)][:8],
        }

    def clear(self) -> None:
        self.live.clear()
        self.recent.clear()


TRACKER = Tracker()
