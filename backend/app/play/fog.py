"""Fog of war, shared.

Each adventure keeps the hexes it has seen ("revealed", scoped to the adventure). A party
shares one adventure, so it shares one map. On top of that, what one hero uncovers is
copied to the adventures of their guildmates, and with the world setting
``fog_sharing = "everyone"`` to a world-wide map that every hero reads as well.
"""

from __future__ import annotations

from typing import Any, Iterable

from app.storage.world_store import ADVENTURE, HERO

SHARED = "fog_shared"  # world meta: hexes anyone has seen (fog_sharing "everyone")
MODES = ("party_guild", "everyone")


def mode(store: Any) -> str:
    m = (store.get_world_meta("settings") or {}).get("fog_sharing")
    return m if m in MODES else "party_guild"


def _merge(old: list[list[int]] | None, new: Iterable[Any]) -> list[list[int]]:
    out = list(old or [])
    known = {tuple(h) for h in out}
    for h in new:
        t = tuple(h)
        if t not in known:
            known.add(t)
            out.append(list(t))
    return out


def seen(store: Any) -> list[list[int]]:
    """The hexes this adventure can see: its own, plus the world's shared map if on."""
    own = store.get_meta("revealed") or []
    if mode(store) == "everyone":
        return _merge(own, store.get_world_meta(SHARED) or [])
    return list(own)


def _guildmates(store: Any, hero_id: str | None) -> list[str]:
    if not hero_id:
        return []
    from app.play import guilds

    g = guilds.of_hero(store, hero_id)
    return [m for m in (g or {}).get("members", []) if m != hero_id]


def reveal(store: Any, hexes: list[list[int]]) -> list[list[int]]:
    """Mark hexes seen by this adventure and share them; returns this adventure's map."""
    new = [list(h) for h in hexes]
    mine = _merge(store.get_meta("revealed") or [], new)
    store.set_meta("revealed", mine)
    if mode(store) == "everyone":
        store.set_world_meta(SHARED, _merge(store.get_world_meta(SHARED) or [], new))
        return mine
    here = ADVENTURE.get()
    from app.play import parties

    heroes = parties.players(store, here) if here else []
    if HERO.get() and HERO.get() not in heroes:
        heroes.append(HERO.get())
    others: set[str] = set()
    for h in heroes:
        for m in _guildmates(store, h):
            adv = parties.adventure_of(store, m)
            if adv and adv != here:
                others.add(adv)
    for adv in others:
        if store.get_adventure_meta(adv, "revealed") is None and store.get_adventure_meta(adv, "play") is None:
            continue  # a guildmate who hasn't started yet: they'll start from the world's map
        old = store.get_adventure_meta(adv, "revealed")
        if old is None:
            old = store.get_world_meta("revealed") or []
        store.set_adventure_meta(adv, "revealed", _merge(old, new))
    return mine


def gather(store: Any) -> None:
    """Start the world-wide map from everything every adventure has seen so far."""
    shared = store.get_world_meta(SHARED) or store.get_world_meta("revealed") or []
    for hexes in store.adventure_values("revealed").values():
        shared = _merge(shared, hexes or [])
    store.set_world_meta(SHARED, shared)
