"""Tracks long-running background jobs (world generation) for the UI to poll."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable

from app.llm.activity import WHAT, WORLD
from app.storage.world_store import ADVENTURE

log = logging.getLogger(__name__)


KIND_LABEL = {"worldgen": "Building the world", "review": "Redoing a step", "rebuild": "Rebuilding the world"}


@dataclass
class JobStep:
    key: str
    label: str
    status: str = "pending"  # pending | running | done
    message: str = ""


@dataclass
class Job:
    id: str
    kind: str
    world_id: str
    status: str = "pending"  # pending | running | done | failed
    steps: list[JobStep] = field(default_factory=list)
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    async def progress(self, key: str, status: str, message: str = "") -> None:
        for step in self.steps:
            if step.key == key:
                step.status = status
                step.message = message
                if status == "running":
                    # The rest of this step's model calls show under its name in the
                    # World builder panel (awaited in the job's own task, so it sticks).
                    WHAT.set(f"{KIND_LABEL.get(self.kind, 'Building')}: {step.label}")


class JobManager:
    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task] = set()

    def start(
        self,
        kind: str,
        world_id: str,
        steps: list[tuple[str, str]],
        work: Callable[[Job], Awaitable[None]],
    ) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, world_id=world_id, steps=[JobStep(k, label) for k, label in steps])
        self.jobs[job.id] = job

        async def runner() -> None:
            ADVENTURE.set("")  # world building is the world's, never one hero's
            WORLD.set(job.world_id)
            job.status = "running"
            try:
                await work(job)
                job.status = "done"
            except Exception as exc:  # surfaced to the UI, not swallowed
                log.exception("Job %s failed", job.id)
                job.status = "failed"
                job.error = str(exc) or exc.__class__.__name__
            finally:
                job.finished_at = time.time()

        task = asyncio.create_task(runner())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def active_for(self, world_id: str) -> Job | None:
        for job in self.jobs.values():
            if job.world_id == world_id and job.status in ("pending", "running"):
                return job
        return None
