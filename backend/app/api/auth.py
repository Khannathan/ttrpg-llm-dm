"""Logging in, joining with an invite code, and the host's invites and player list."""

from __future__ import annotations

import os
import time
from collections import defaultdict, deque
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.accounts import AccountError
from app.api.access import COOKIE, current_account, is_local, require_account, server_full
from app.api.worlds import _open, _state
from app.events import stream

router = APIRouter(prefix="/api", tags=["accounts"])

LOGIN_TRIES = 10
LOGIN_WINDOW_S = 600
_failures: dict[str, deque] = defaultdict(deque)


class Login(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class Join(BaseModel):
    code: str = Field(min_length=4, max_length=40)
    name: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class CodeOnly(BaseModel):
    code: str = Field(min_length=4, max_length=40)


class AccountEdit(BaseModel):
    name: str | None = Field(None, max_length=40)
    password: str | None = Field(None, max_length=200)
    current_password: str | None = Field(None, max_length=200)


def _fail(err: AccountError):
    raise HTTPException(err.status, str(err)) from err


def _limit(request: Request) -> str:
    peer = request.client.host if request.client else "?"
    tries = _failures[peer]
    now = time.time()
    while tries and now - tries[0] > LOGIN_WINDOW_S:
        tries.popleft()
    if len(tries) >= LOGIN_TRIES:
        raise HTTPException(429, "Too many wrong tries. Wait ten minutes and try again.")
    return peer


def _sign_in(request: Request, response: Response, account: dict[str, Any]) -> dict[str, Any]:
    app = _state(request)
    full = server_full(app, account)
    if full:
        raise HTTPException(403, full)
    token = app.accounts.start_session(account["id"])
    response.set_cookie(
        COOKIE, token, max_age=30 * 86400, httponly=True, samesite="lax", path="/"
    )
    return me(request, account)


def me(request: Request, account: dict[str, Any] | None = None) -> dict[str, Any]:
    app = _state(request)
    account = account or current_account(request)
    server = app.settings.get().server
    online = app.accounts.online(app.events.connected())
    return {
        "account": app.accounts.get(account["id"]) if account else None,
        "local": is_local(request),
        "server": {
            "max_players": None if server.lift_cap else server.max_players,
            "online": [{"id": a["id"], "name": a["name"]} for a in online],
            # host.bat sets this to the Tailscale address friends use.
            "share_url": os.environ.get("TTRPG_SHARE_URL") or None,
        },
    }


@router.get("/auth/me")
def get_me(request: Request) -> dict[str, Any]:
    return me(request)


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response) -> dict[str, Any]:
    peer = _limit(request)
    try:
        account = _state(request).accounts.authenticate(body.name, body.password)
    except AccountError as err:
        _failures[peer].append(time.time())
        _fail(err)
    return _sign_in(request, response, account)


@router.post("/auth/logout")
def logout(request: Request, response: Response) -> dict[str, Any]:
    app = _state(request)
    token = request.cookies.get(COOKIE)
    account = current_account(request)
    if token:
        app.accounts.end_session(token)
    if account and not is_local(request):
        app.accounts.sign_off(account["id"])
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.post("/auth/invite")
def peek_invite(body: CodeOnly, request: Request) -> dict[str, Any]:
    """What world a code is for, so the join page can name it."""
    app = _state(request)
    _limit(request)
    try:
        invite = app.accounts.peek_invite(body.code)
    except AccountError as err:
        _failures[request.client.host if request.client else "?"].append(time.time())
        _fail(err)
    world = app.worlds.open(invite["world_id"]) if app.worlds.exists(invite["world_id"]) else None
    overview = (world.get_meta("overview") or {}) if world else {}
    return {"world_id": invite["world_id"], "world_name": overview.get("name", "a world"),
            "tagline": overview.get("tagline", "")}


@router.post("/auth/join")
def join(body: Join, request: Request, response: Response) -> dict[str, Any]:
    """A new player: make an account from an invite code. Someone who already has an
    account can use their own name and password here too, and just joins the world."""
    app = _state(request)
    peer = _limit(request)
    try:
        invite = app.accounts.peek_invite(body.code)
        existing = app.accounts.by_name(body.name)
        if existing is not None:
            account = app.accounts.authenticate(body.name, body.password)
        else:
            account = app.accounts.create(body.name, body.password)
        full = server_full(app, account)
        if full:
            raise HTTPException(403, full)
        app.accounts.redeem(invite["code"], account["id"])
    except AccountError as err:
        if err.status in (401, 404):
            _failures[peer].append(time.time())
        _fail(err)
    out = _sign_in(request, response, account)
    return {**out, "world_id": invite["world_id"]}


@router.post("/auth/redeem")
def redeem(body: CodeOnly, request: Request) -> dict[str, Any]:
    """A signed-in player uses another invite code to join one more world."""
    account = require_account(request)
    try:
        world_id = _state(request).accounts.redeem(body.code, account["id"])
    except AccountError as err:
        _fail(err)
    return {"world_id": world_id}


@router.patch("/auth/me")
def edit_me(body: AccountEdit, request: Request) -> dict[str, Any]:
    account = require_account(request)
    try:
        _state(request).accounts.update(
            account["id"], name=body.name, password=body.password or None,
            current_password=body.current_password,
        )
    except AccountError as err:
        _fail(err)
    return me(request)


# ---- the host's view of a world's players --------------------------------------------


@router.get("/worlds/{world_id}/members")
def members(world_id: str, request: Request) -> dict[str, Any]:
    _open(request, world_id)
    app = _state(request)
    watching = app.events.watching(world_id)
    people = app.accounts.members(world_id)
    host = app.accounts.host()
    if not any(p["id"] == host["id"] for p in people):
        people.insert(0, {**host, "joined_at": None})
    owners = {}
    for c in _open(request, world_id).list_characters(owner="player"):
        owners.setdefault(c.get("account_id") or host["id"], []).append(c["name"])
    return {
        "members": [
            {**p, "here": p["id"] in watching, "characters": owners.get(p["id"], [])}
            for p in people
        ],
        "invites": app.accounts.invites(world_id),
    }


@router.post("/worlds/{world_id}/invites", status_code=201)
def make_invite(world_id: str, request: Request) -> dict[str, Any]:
    _open(request, world_id)
    app = _state(request)
    account = require_account(request)
    return app.accounts.make_invite(world_id, account["id"], app.settings.get().server.invite_days)


@router.delete("/worlds/{world_id}/invites/{code}", status_code=204)
def revoke_invite(world_id: str, code: str, request: Request) -> None:
    _state(request).accounts.revoke_invite(world_id, code)


@router.delete("/worlds/{world_id}/members/{account_id}", status_code=204)
def remove_member(world_id: str, account_id: str, request: Request) -> None:
    _state(request).accounts.remove_member(account_id, world_id)
    _state(request).events.publish(world_id, "presence", {})


@router.post("/worlds/{world_id}/members/{account_id}/kick", status_code=204)
def kick(world_id: str, account_id: str, request: Request) -> None:
    """Host: send a player home now (they're logged out everywhere)."""
    app = _state(request)
    target = app.accounts.get(account_id)
    if not target or target.get("role") == "host":
        raise HTTPException(400, "You can't send yourself home")
    app.accounts.send_home(account_id)
    app.events.publish(world_id, "kicked", {"account": account_id})
    app.events.publish(world_id, "presence", {})


# ---- live events -------------------------------------------------------------------------


@router.get("/worlds/{world_id}/events")
async def events(world_id: str, request: Request) -> StreamingResponse:
    """Server-sent events for this world: narration, changes, who's here."""
    _open(request, world_id)
    app = _state(request)
    account = require_account(request)

    def presence() -> None:
        app.events.publish(world_id, "presence", {"here": sorted(app.events.watching(world_id))})

    return StreamingResponse(
        stream(app.events, world_id, account["id"], request.is_disconnected, presence),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
