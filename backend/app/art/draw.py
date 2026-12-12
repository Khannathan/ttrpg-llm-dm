"""Asking the model for a drawing, and the background worker that works through each
world's queue when the GPU is quiet.

On one 8 GB GPU the world model and the DM model can't both be loaded, so drawing with the
world model swaps them. The worker only draws once nothing has asked the model anything for
``QUIET_S`` seconds, and then works through the queue while it stays quiet. With the DM
model drawing (setting ``art_model``), it only waits for the GPU to be free.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

from pydantic import BaseModel, Field

from app.art import frame, gallery, library
from app.llm.activity import doing, in_world
from app.llm.gate import background
from app.llm.client import LLMError
from app.llm.structured import job, two_machines

log = logging.getLogger(__name__)

TICK_S = float(os.environ.get("TTRPG_ART_TICK", os.environ.get("TTRPG_CLOCK_TICK", "5")))
QUIET_S = 90.0  # nothing asked of the model for this long: the world model may take over
PER_TICK = 4  # drawings per world per tick at most
TRIES = 2  # the model's tries before the library steps in


class Drawing(BaseModel):
    rows: list[str] = Field(description="The picture, one string per row, plain ASCII characters only")


SYSTEM = (
    "You draw small ASCII-art pictures for a fantasy card game. Use only plain ASCII characters "
    "(letters, digits, punctuation and spaces): no emoji, box-drawing or other Unicode. Draw a clear "
    "silhouette with lines like / \\ | _ - ( ) < > and shading like . : * # sparingly. No words or "
    "labels in the picture."
)


def messages(subject: dict[str, Any]) -> list[dict[str, str]]:
    width, height = frame.size_for(subject["kind"])
    what = {"card": "the action or object on this card", "foe": "this creature", "boss": "this boss, big and imposing"}[subject["kind"]]
    return [
        {"role": "system", "content": SYSTEM},
        {
            "role": "user",
            "content": (
                f"Draw {what}: {subject['name']}. {subject['text']}\n"
                f"The picture must be exactly {height} rows, each at most {width} characters wide. "
                "Leave a little space around it."
            ),
        },
    ]


async def draw_one(llm: Any, role: str, subject: dict[str, Any]) -> tuple[list[str], str]:
    """The model's drawing, cleaned to fit the frame, or the library's when it fails twice."""
    width, height = frame.size_for(subject["kind"])
    for _ in range(TRIES):
        try:
            with job("art"), background(), doing(f"Drawing {subject['name']}"):
                out = await llm.generate_json(role, Drawing, messages(subject), temperature=0.7)
        except LLMError as exc:
            log.info("Drawing %s failed: %s", subject["key"], exc)
            break
        rows = frame.clean(out.rows, width, height)
        if rows:
            return rows, "ai"
    return library.draw(subject["name"], subject["text"], subject["kind"]), "library"


class ArtWorker:
    """Draws queued designs in the background, a few at a time, while the model is quiet."""

    def __init__(self, app_state: Any):
        self.app = app_state
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if TICK_S > 0 and self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            try:
                await self.tick()
            except Exception:
                log.exception("Drawing art failed")

    def role(self) -> str | None:
        model = self.app.settings.get().llm.art_model
        return None if model == "off" else model

    def quiet(self, role: str, now: float) -> bool:
        llm = self.app.llm
        if two_machines(llm):
            # The drawing model has its own machine: draw whenever it has nothing else to
            # do, and still wait a little after world building asked it something.
            gate = llm.gate(role) if hasattr(llm, "gate") else None
            if gate is not None and gate.locked():
                return False
            used = (getattr(llm, "last_used_by", None) or {}).get(role, 0.0)
            return role == "dm" or now - float(used) >= QUIET_S
        busy = getattr(llm, "busy", None)
        gate = getattr(llm, "_gpu", None)
        if (busy() if busy else gate is not None and gate.locked()):
            return False
        if role == "dm":
            return True
        return now - float(getattr(llm, "last_used", 0.0)) >= QUIET_S

    async def tick(self, now: float | None = None) -> int:
        role = self.role()
        drawn = 0
        if not role:  # drawing is off: the library fills every queue at once
            for world_id in list(self.app.visits):
                if self.app.worlds.exists(world_id):
                    store = self.app.worlds.open(world_id)
                    for subject in gallery.queued(store):
                        gallery.put(store, subject["key"], library.draw(subject["name"], subject["text"], subject["kind"]), "library")
                        drawn += 1
            return drawn
        for world_id in list(self.app.visits):
            if not self.app.worlds.exists(world_id):
                continue
            store = self.app.worlds.open(world_id)
            for subject in gallery.queued(store)[:PER_TICK]:
                if not self.quiet(role, now or time.time()):
                    return drawn
                with in_world(world_id):
                    rows, by = await draw_one(self.app.llm, role, subject)
                gallery.put(store, subject["key"], rows, by)
                drawn += 1
            if drawn:
                self.app.events.publish(world_id, "art", {"drawn": drawn})
        return drawn
