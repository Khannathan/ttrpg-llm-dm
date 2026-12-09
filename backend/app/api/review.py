"""Reviewing world creation step by step (see app/worldgen/review.py)."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.worlds import _open, _start_generation, _state
from app.jobs import Job
from app.storage.world_store import WorldStore
from app.worldgen import review as rv
from app.worldgen.settings import WorldSettings

router = APIRouter(prefix="/api", tags=["review"])


class Draft(BaseModel):
    data: dict[str, Any]


class Rewrite(BaseModel):
    indices: list[int] = Field(min_length=1)
    instructions: str = Field("", max_length=2000)


class Addition(BaseModel):
    description: str = Field(min_length=1, max_length=2000)


class Redo(BaseModel):
    instructions: str = Field("", max_length=2000)


class Back(BaseModel):
    step: str
    redo_later: bool = False


class Go(BaseModel):
    stop_reviewing: bool = False


def _idle(request: Request, world_id: str) -> WorldStore:
    store = _open(request, world_id)
    if _state(request).jobs.active_for(world_id):
        raise HTTPException(409, "The model is still working on this world")
    return store


def _settings(store: WorldStore) -> WorldSettings:
    return WorldSettings.model_validate(store.get_meta("settings"))


def _do(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except rv.ReviewError as exc:
        raise HTTPException(422, str(exc)) from exc


def _model_job(request: Request, world_id: str, label: str, work: Callable[[], Awaitable[Any]]) -> dict[str, Any]:
    """Model work runs as a job the page polls, like world creation itself."""

    async def run(job: Job) -> None:
        await job.progress("review", "running")
        try:
            await work()
        except rv.ReviewError as exc:
            raise RuntimeError(str(exc)) from exc
        await job.progress("review", "done")

    job = _state(request).jobs.start("review", world_id, [("review", label)], run)
    return {"job_id": job.id}


@router.get("/worlds/{world_id}/review")
def get_review(world_id: str, request: Request) -> dict[str, Any]:
    return _do(lambda: rv.view(_open(request, world_id)))


@router.put("/worlds/{world_id}/review/parts/{part}")
def save_part(world_id: str, part: str, body: Draft, request: Request) -> dict[str, Any]:
    store = _idle(request, world_id)
    return _do(lambda: rv.save(store, part, body.data))


@router.delete("/worlds/{world_id}/review/parts/{part}/{index}")
def remove_entry(world_id: str, part: str, index: int, request: Request) -> dict[str, Any]:
    store = _idle(request, world_id)
    return _do(lambda: rv.remove(store, part, index))


@router.post("/worlds/{world_id}/review/parts/{part}/rewrite", status_code=202)
async def rewrite_entries(world_id: str, part: str, body: Rewrite, request: Request) -> dict[str, Any]:
    store = _idle(request, world_id)
    _do(lambda: rv.view(store))
    llm = _state(request).llm
    n = len(body.indices)
    return _model_job(
        request,
        world_id,
        f"Rewriting {n} entr{'y' if n == 1 else 'ies'}",
        lambda: rv.rewrite(llm, store, _settings(store), part, body.indices, body.instructions),
    )


@router.post("/worlds/{world_id}/review/parts/{part}/add", status_code=202)
async def add_entry(world_id: str, part: str, body: Addition, request: Request) -> dict[str, Any]:
    store = _idle(request, world_id)
    _do(lambda: rv.view(store))
    llm = _state(request).llm
    return _model_job(
        request, world_id, "Writing a new entry", lambda: rv.add(llm, store, _settings(store), part, body.description)
    )


@router.post("/worlds/{world_id}/review/redo", status_code=202)
async def redo_step(world_id: str, body: Redo, request: Request) -> dict[str, Any]:
    """Make the current step again; the run stops at it again for another look."""
    store = _idle(request, world_id)
    _do(lambda: rv.redo(store, body.instructions))
    store.set_meta("status", "generating")
    job = _start_generation(request, world_id, store, _settings(store))
    return {"job_id": job.id}


@router.post("/worlds/{world_id}/review/back")
def back(world_id: str, body: Back, request: Request) -> dict[str, Any]:
    store = _idle(request, world_id)
    return _do(lambda: rv.go_back(store, body.step, body.redo_later))


@router.post("/worlds/{world_id}/review/reroll-map")
def reroll_map(world_id: str, request: Request) -> dict[str, Any]:
    store = _idle(request, world_id)
    return _do(lambda: rv.reroll_map(_state(request).llm, store, _settings(store)))


@router.post("/worlds/{world_id}/review/continue", status_code=202)
async def go_on(world_id: str, body: Go, request: Request) -> dict[str, Any]:
    """Approve this step and run on to the next stop (or to the end)."""
    store = _idle(request, world_id)
    _do(lambda: rv.approve(store, body.stop_reviewing))
    job = _start_generation(request, world_id, store, _settings(store))
    return {"job_id": job.id}
