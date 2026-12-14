"""The world editor: structured edits, map painting, AI drafts, link checks, export/import."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.lore import _ready
from app.api.worlds import _state
from app.editor import edit, links, mapedit, regen, transfer
from app.editor.fields import EditError, schema
from app.llm.client import LLMError

router = APIRouter(prefix="/api", tags=["editor"])


def _map_ready(request: Request, world_id: str):
    """A finished world, or one being reviewed at its map step (the map preview paints too)."""
    from app.api.worlds import _open
    from app.worldgen import review

    store = _open(request, world_id)
    if review.current(store) == "map" and not _state(request).jobs.active_for(world_id):
        return store
    return _ready(request, world_id)


def _do(fn):
    try:
        return fn()
    except EditError as exc:
        raise HTTPException(400, str(exc)) from exc


class FormBody(BaseModel):
    form: dict[str, Any]


class CreateBody(BaseModel):
    kind: str
    form: dict[str, Any]


class PaintBody(BaseModel):
    hex: tuple[int, int]
    brush: int = Field(0, ge=0, le=mapedit.MAX_BRUSH)
    terrain: str | None = None
    region_id: str | None = None


class MoveBody(BaseModel):
    entity_id: str
    hex: tuple[int, int]


class PlaceBody(BaseModel):
    kind: Literal["settlement", "poi"]
    name: str = Field(min_length=1, max_length=80)
    place_kind: str
    hex: tuple[int, int]


class RoadBody(BaseModel):
    from_id: str
    to_id: str


class RegenBody(BaseModel):
    guidance: str = Field("", max_length=600)


class FixBody(BaseModel):
    issue_id: str
    choice: int = 0


class SettingsBody(BaseModel):
    world_pace: Literal["still", "slow", "normal", "fast"] | None = None
    offscreen_fall: bool | None = None
    skill_pace: float | None = None
    fog_sharing: Literal["party_guild", "everyone"] | None = None


@router.get("/editor/schema")
def editor_schema() -> dict[str, Any]:
    return schema()


@router.patch("/worlds/{world_id}/editor/entities/{entity_id}")
def update_entity(world_id: str, entity_id: str, body: FormBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _do(lambda: edit.update(store, entity_id, body.form))


@router.post("/worlds/{world_id}/editor/entities", status_code=201)
def create_entity(world_id: str, body: CreateBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    if body.kind in ("settlement", "poi"):
        raise HTTPException(400, "Add towns and places on the map, so they have a spot")
    return _do(lambda: edit.create(store, body.kind, body.form))


@router.delete("/worlds/{world_id}/editor/entities/{entity_id}", status_code=204)
def delete_entity(world_id: str, entity_id: str, request: Request) -> None:
    store = _ready(request, world_id)
    _do(lambda: edit.delete(store, entity_id))


@router.get("/worlds/{world_id}/editor/history")
def history(world_id: str, request: Request, target: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    store = _ready(request, world_id)
    rows = store.list_edits(target, min(200, max(1, limit)))
    # The snapshots can be large (whole map strokes); the list needs only the labels.
    return [{k: v for k, v in r.items() if k not in ("before", "after")} for r in rows]


@router.post("/worlds/{world_id}/editor/history/{edit_id}/undo")
def undo(world_id: str, edit_id: int, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _do(lambda: edit.restore(store, edit_id))


@router.post("/worlds/{world_id}/editor/map/paint")
def paint(world_id: str, body: PaintBody, request: Request) -> dict[str, Any]:
    store = _map_ready(request, world_id)
    return _do(lambda: mapedit.paint(store, list(body.hex), body.brush, body.terrain, body.region_id))


@router.post("/worlds/{world_id}/editor/map/move")
def move(world_id: str, body: MoveBody, request: Request) -> dict[str, Any]:
    store = _map_ready(request, world_id)
    return _do(lambda: mapedit.move_place(store, body.entity_id, list(body.hex)))


@router.post("/worlds/{world_id}/editor/map/place", status_code=201)
def place(world_id: str, body: PlaceBody, request: Request) -> dict[str, Any]:
    store = _map_ready(request, world_id)
    return _do(lambda: mapedit.add_place(store, body.kind, body.name, list(body.hex), body.place_kind))


@router.post("/worlds/{world_id}/editor/map/roads")
def add_road(world_id: str, body: RoadBody, request: Request) -> dict[str, Any]:
    store = _map_ready(request, world_id)
    return _do(lambda: mapedit.add_road(store, body.from_id, body.to_id))


@router.delete("/worlds/{world_id}/editor/map/roads/{index}")
def remove_road(world_id: str, index: int, request: Request) -> dict[str, Any]:
    store = _map_ready(request, world_id)
    return _do(lambda: mapedit.remove_road(store, index))


@router.post("/worlds/{world_id}/editor/regenerate/{entity_id}")
async def regenerate(world_id: str, entity_id: str, body: RegenBody, request: Request) -> dict[str, Any]:
    """A fresh draft from the world-building model. Nothing is saved."""
    store = _ready(request, world_id)
    try:
        return await regen.draft(_state(request).llm, store, entity_id, body.guidance)
    except EditError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/worlds/{world_id}/editor/links")
def check_links(world_id: str, request: Request) -> list[dict[str, Any]]:
    return links.check(_ready(request, world_id))


@router.post("/worlds/{world_id}/editor/links/fix")
def fix_link(world_id: str, body: FixBody, request: Request) -> list[dict[str, Any]]:
    store = _ready(request, world_id)
    return _do(lambda: links.fix(store, body.issue_id, body.choice))


@router.patch("/worlds/{world_id}/settings")
def world_settings(world_id: str, body: SettingsBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    changes = body.model_dump(exclude_none=True)
    return _do(lambda: transfer.update_settings(store, changes))


@router.get("/worlds/{world_id}/export")
def export(world_id: str, request: Request) -> Response:
    _ready(request, world_id)
    filename, blob = transfer.export_world(_state(request).worlds, world_id)
    return Response(
        blob,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/worlds/{world_id}/bug-report")
def bug_report(world_id: str, request: Request) -> Response:
    """The world, the model reply logs and the settings in one zip, to send when something
    goes wrong (the LM Studio password is left out)."""
    try:
        if not _state(request).worlds.path_for(world_id).exists():
            raise KeyError(world_id)
    except KeyError:
        raise HTTPException(404, "No such world") from None
    settings = _state(request).settings.get().model_dump(mode="json")
    filename, blob = transfer.bug_report(_state(request).worlds, world_id, settings)
    return Response(
        blob,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/worlds/import", status_code=201)
async def import_(request: Request) -> dict[str, Any]:
    """The request body is the exported .zip file itself."""
    blob = await request.body()
    return _do(lambda: transfer.import_world(_state(request).worlds, blob))
