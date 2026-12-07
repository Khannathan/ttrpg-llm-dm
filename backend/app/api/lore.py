"""Codex editing: write, edit, delete, undo, and AI drafts the player accepts or discards."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.access import current_account
from app.api.worlds import _open, _state
from app.llm.client import LLMError
from app.lore.writer import CATEGORIES, LoreDraft, expand_entry, write_entry

router = APIRouter(prefix="/api", tags=["codex"])

Category = Literal[tuple(CATEGORIES)]  # type: ignore[valid-type]


class NewEntry(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    category: Category = "player"
    body: str = Field(min_length=1, max_length=20000)
    from_ai: bool = Field(False, description="True when the text is an accepted AI draft")


class EntryEdit(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=120)
    category: Category | None = None
    body: str | None = Field(None, min_length=1, max_length=20000)
    from_ai: bool = False


class ExpandRequest(BaseModel):
    instruction: str = Field("", max_length=1000)


class DraftRequest(BaseModel):
    request: str = Field(min_length=3, max_length=1000)
    category: Category = "player"


class RestoreRequest(BaseModel):
    revision_id: int


def _ready(request: Request, world_id: str):
    store = _open(request, world_id)
    if store.get_meta("status") != "ready":
        raise HTTPException(409, "This world is still being created")
    return store


def _entry(store, lore_id: str) -> dict[str, Any]:
    entry = store.get_lore(lore_id)
    if not entry or not entry["discovered"]:
        raise HTTPException(404, "No such lore entry")
    return entry


AUTHORS = "lore_authors"  # meta: lore id -> account id of the player who wrote it


def _may_change(request: Request, store, lore_id: str) -> None:
    """The host may change any entry; a player only the entries they wrote."""
    account = current_account(request)
    if account is None or account["role"] == "host":
        return
    if (store.get_meta(AUTHORS) or {}).get(lore_id) != account["id"]:
        raise HTTPException(403, "Only the host, or the player who wrote an entry, can change it")


@router.get("/lore/categories")
def categories() -> list[str]:
    return CATEGORIES


@router.post("/worlds/{world_id}/lore", status_code=201)
def add_entry(world_id: str, body: NewEntry, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    lore_id = store.add_lore(
        body.title.strip(), body.category, body.body.strip(), source="expanded" if body.from_ai else "player"
    )
    account = current_account(request)
    if account:
        store.set_meta(AUTHORS, {**(store.get_meta(AUTHORS) or {}), lore_id: account["id"]})
    store.log_event("lore_added", {"lore_id": lore_id, "title": body.title, "from_ai": body.from_ai})
    return store.get_lore(lore_id)


@router.patch("/worlds/{world_id}/lore/{lore_id}")
def edit_entry(world_id: str, lore_id: str, body: EntryEdit, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    _entry(store, lore_id)
    _may_change(request, store, lore_id)
    updated = store.update_lore(
        lore_id,
        title=body.title.strip() if body.title else None,
        body=body.body.strip() if body.body else None,
        category=body.category,
        source="expanded" if body.from_ai else None,
    )
    store.log_event("lore_edited", {"lore_id": lore_id, "from_ai": body.from_ai})
    return updated


@router.delete("/worlds/{world_id}/lore/{lore_id}", status_code=204)
def delete_entry(world_id: str, lore_id: str, request: Request) -> None:
    store = _ready(request, world_id)
    entry = _entry(store, lore_id)
    _may_change(request, store, lore_id)
    if entry["source"] == "generated" or entry["entity_id"]:
        raise HTTPException(409, "Entries the world was created with can be edited but not deleted")
    store.delete_lore(lore_id)
    store.log_event("lore_deleted", {"lore_id": lore_id, "title": entry["title"]})


@router.get("/worlds/{world_id}/lore/{lore_id}/revisions")
def revisions(world_id: str, lore_id: str, request: Request) -> list[dict[str, Any]]:
    store = _open(request, world_id)
    _entry(store, lore_id)
    return store.lore_revisions(lore_id)


@router.post("/worlds/{world_id}/lore/{lore_id}/restore")
def restore(world_id: str, lore_id: str, body: RestoreRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    _entry(store, lore_id)
    _may_change(request, store, lore_id)
    restored = store.restore_lore(lore_id, body.revision_id)
    if restored is None:
        raise HTTPException(404, "No such revision")
    store.log_event("lore_restored", {"lore_id": lore_id, "revision_id": body.revision_id})
    return restored


@router.post("/worlds/{world_id}/lore/{lore_id}/expand")
async def expand(world_id: str, lore_id: str, body: ExpandRequest, request: Request) -> LoreDraft:
    """Ask the AI for a longer version of an entry. Returns a draft; nothing is saved."""
    store = _ready(request, world_id)
    _entry(store, lore_id)
    try:
        return await expand_entry(_state(request).llm, store, lore_id, body.instruction)
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/worlds/{world_id}/lore/draft")
async def draft(world_id: str, body: DraftRequest, request: Request) -> LoreDraft:
    """Ask the AI to write a new entry. Returns a draft; nothing is saved."""
    store = _ready(request, world_id)
    try:
        return await write_entry(_state(request).llm, store, body.request, body.category)
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
