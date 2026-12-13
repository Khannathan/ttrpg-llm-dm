"""Who may reach the server, who they are, and what they may do.

Three checks run on every request, before any route:

1. **Network.** Only this PC and Tailscale addresses connect (plus the home network if the
   host turns on ``allow_lan``). Nothing reaches the game from the open internet even if
   the server is started on every address.
2. **Who.** A session cookie names the account. A request from this PC itself is the host
   with no password (``local_is_host``), so solo play needs no login.
3. **What.** Host-only routes (creating, editing and deleting worlds, settings, backups,
   invites) are refused to players, and a player only sees worlds they were invited to.
   Finer rules (whose character, whose codex entry) live in the routes.
"""

from __future__ import annotations

import ipaddress
import time
import re
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app.llm import activity
from app.play import adventures, parties

COOKIE = "ttrpg_session"

_TAILSCALE = [ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48")]
_HOME = [
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fe80::/10", "fc00::/7")
]
# Starlette's TestClient reports this instead of an address; a real socket never does.
_TEST_PEER = "testclient"

OPEN = "open"
LOGIN = "login"
HOST = "host"

_OPEN_PATHS = {"/api/health", "/api/auth/me", "/api/auth/login", "/api/auth/join", "/api/auth/invite"}
_WORLD = re.compile(r"^/api/worlds/([^/]+)(?:/(.*))?$")


def _ip(host: str | None):
    try:
        ip = ipaddress.ip_address(host or "")
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        return ip.ipv4_mapped
    return ip


def is_local(request: Request) -> bool:
    """This PC itself, not through a proxy (a proxy would make every friend look local)."""
    host = request.client.host if request.client else None
    if "x-forwarded-for" in request.headers or "forwarded" in request.headers:
        return False
    if host == _TEST_PEER:
        return True
    ip = _ip(host)
    return bool(ip and ip.is_loopback)


def network_allowed(host: str | None, allow_lan: bool) -> bool:
    if host == _TEST_PEER:
        return True
    ip = _ip(host)
    if ip is None:
        return False
    if ip.is_loopback or any(ip in net for net in _TAILSCALE if ip.version == net.version):
        return True
    return allow_lan and any(ip in net for net in _HOME if ip.version == net.version)


def rule_for(method: str, path: str) -> str:
    """How much a request needs: nothing, a login, or the host."""
    if not path.startswith("/api/") or path in _OPEN_PATHS:
        return OPEN
    if path.startswith("/api/settings") or path == "/api/llm/bench":
        return HOST
    if path == "/api/worlds" and method == "POST":
        return HOST
    if path == "/api/worlds/import":
        return HOST
    m = _WORLD.match(path)
    if m:
        rest = m.group(2) or ""
        if rest == "" and method == "DELETE":
            return HOST
        if rest in ("resume", "export", "settings", "invites", "members") or rest.startswith(
            ("editor/", "backups", "invites/", "members/", "review", "rebuild")
        ):
            return HOST
        if re.match(r"^classes/[^/]+/abilities", rest) and method != "GET":
            return HOST
    return LOGIN


def world_of(path: str) -> str | None:
    m = _WORLD.match(path)
    if not m or m.group(1) == "import":
        return None
    return m.group(1)


def current_account(request: Request) -> dict[str, Any] | None:
    """The signed-in account, set by the middleware."""
    return getattr(request.state, "account", None)


def require_account(request: Request) -> dict[str, Any]:
    account = current_account(request)
    if account is None:
        raise HTTPException(401, "Log in first")
    return account


def is_host(request: Request) -> bool:
    account = current_account(request)
    return bool(account and account["role"] == "host")


def _deny(status: int, detail: str, code: str = "") -> JSONResponse:
    return JSONResponse({"detail": detail, "code": code}, status_code=status)


def resolve(request: Request) -> dict[str, Any] | None:
    app = request.app.state.app
    token = request.cookies.get(COOKIE)
    account = app.accounts.from_token(token) if token else None
    if account is None and is_local(request) and app.settings.get().server.local_is_host:
        account = app.accounts.host()
    return account


def server_full(app, account: dict[str, Any]) -> str | None:
    """Why this account can't come online now, or None."""
    server = app.settings.get().server
    if account["role"] == "host" or server.lift_cap:
        return None
    online = app.accounts.online(app.events.connected())
    if any(a["id"] == account["id"] for a in online):
        return None
    if len(online) >= server.max_players:
        return (
            f"The world is full: {len(online)} of {server.max_players} players are online. "
            "Try again when someone leaves."
        )
    return None


async def middleware(request: Request, call_next):
    app = request.app.state.app
    server = app.settings.get().server
    peer = request.client.host if request.client else None
    if not network_allowed(peer, server.allow_lan):
        return _deny(403, "This game only accepts players on the host's Tailscale network.", "network")

    path = request.url.path
    method = request.method
    need = rule_for(method, path)
    account = resolve(request)
    request.state.account = account
    if need == OPEN:
        return await call_next(request)
    if account is None:
        return _deny(401, "Log in first", "login")
    full = server_full(app, account)
    if full:
        return _deny(403, full, "full")
    if need == HOST and account["role"] != "host":
        return _deny(403, "Only the host can do that", "host")
    world_id = world_of(path)
    if world_id and account["role"] != "host" and not app.accounts.is_member(account["id"], world_id):
        return _deny(404, f"No world '{world_id}'", "member")
    app.accounts.touch(account["id"])
    if world_id and app.worlds.exists(world_id):
        app.visits[world_id] = time.time()
        activity.WORLD.set(world_id)  # its model calls show in this world's World builder panel
        # Everything this request does to the world happens in this player's own adventure.
        store = app.worlds.open(world_id)
        hero = adventures.enter(store, account["id"], app.accounts.host()["id"])
        request.state.hero_id = hero
    response = await call_next(request)
    if path.endswith("/play/vesperfall/position"):
        return response  # coordinates are not gameplay changes
    if world_id and method != "GET" and response.status_code < 400:
        # Tell everyone else looking at this world to refresh what changed.
        m = _WORLD.match(path)
        area = ((m.group(2) or "") if m else "").split("/")[0] or "world"
        hero = getattr(request.state, "hero_id", "")
        if hero and area == "play" and app.worlds.exists(world_id):
            hero = parties.adventure_of(app.worlds.open(world_id), hero)
        app.events.publish(
            world_id, "changed", {"area": area, "by": account["id"], "who": account["name"], "hero": hero}
        )
    return response
