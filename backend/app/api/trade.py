"""Trading between players' heroes on the same tile."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.lore import _ready
from app.api.play import _me
from app.api.worlds import _state
from app.play import adventures, parties
from app.play import trade as trd

router = APIRouter(prefix="/api/worlds/{world_id}/play/trade", tags=["trade"])


class OpenRequest(BaseModel):
    character_id: str


class OfferItem(BaseModel):
    id: str
    qty: int = Field(1, ge=1)


class OfferRequest(BaseModel):
    items: list[OfferItem] = Field(default_factory=list, max_length=28)
    gold: int = Field(0, ge=0)


def _call(fn) -> Any:
    try:
        return fn()
    except trd.TradeError as exc:
        raise HTTPException(400, str(exc)) from exc


def _tell(request: Request, world_id: str, t: dict[str, Any]) -> None:
    _state(request).events.publish(world_id, "trade", {"heroes": [t["a"], t["b"]]})


def _out(store, me: str) -> dict[str, Any]:
    return {"trade": trd.view(store, trd.of(store, me), me)}


@router.get("")
def current(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _out(store, _me(request))


@router.post("")
def open_trade(world_id: str, body: OpenRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    me = _me(request)
    t = _call(lambda: trd.open_trade(store, me, body.character_id))
    _tell(request, world_id, t)
    return _out(store, me)


@router.put("/{trade_id}")
def offer(world_id: str, trade_id: str, body: OfferRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    me = _me(request)
    t = _call(lambda: trd.offer(store, trade_id, me, [i.model_dump() for i in body.items], body.gold))
    _tell(request, world_id, t)
    return _out(store, me)


@router.post("/{trade_id}/accept")
def accept(world_id: str, trade_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    me = _me(request)
    t = _call(lambda: trd.accept(store, trade_id, me))
    if t.get("done"):
        told: set[str] = set()
        for hero, other in ((t["a"], t["b"]), (t["b"], t["a"])):
            adventure = parties.adventure_of(store, hero)
            if adventure in told:
                continue  # one party, one story: once is enough
            told.add(adventure)
            got = t["given"][other] + ([f"{t['offer'][other]['gold']} gold"] if t["offer"][other]["gold"] else [])
            gave = t["given"][hero] + ([f"{t['offer'][hero]['gold']} gold"] if t["offer"][hero]["gold"] else [])
            text = f"{t['names'][hero]} trades with {t['names'][other]}: gives {', '.join(gave) or 'nothing'}, gets {', '.join(got) or 'nothing'}."
            with adventures.playing(adventure):
                play = store.get_meta("play") or {}
                store.add_message("trade", text, {"event": "player_trade", "hero": hero}, play.get("turn", 0))
    _tell(request, world_id, t)
    return {**_out(store, me), "done": bool(t.get("done"))}


@router.delete("/{trade_id}")
def cancel(world_id: str, trade_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    me = _me(request)
    t = trd.cancel(store, trade_id, me)
    if t:
        _tell(request, world_id, t)
    return _out(store, me)
