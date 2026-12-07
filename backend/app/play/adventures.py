"""Each hero has their own adventure in a shared world.

A world is shared by everyone invited to it; the map, codex, NPCs, factions, shops and
the clock are the world's. What used to be "the adventure" (the story log, where the
party stands, its fog of war, quests, reputation, companions, the running summary) is
kept per hero, keyed by the hero's id (see ``SCOPED_META`` in the world store).

Every request about a world runs inside one adventure: the account's **active hero** in
that world, remembered in the world's ``active_heroes`` meta. Worlds from before this
had one adventure; the first time such a world is opened it becomes its hero's own.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from app.play import parties
from app.storage.world_store import ADVENTURE, HERO, SCOPED_META, WorldStore, scoped_key
from app.worldgen.hexmap import REVEAL_RADIUS, reveal_around

ACTIVE = "active_heroes"  # account id -> hero id
MIGRATED = "adventures_split"


def active_hero(store: WorldStore, account_id: str) -> str | None:
    return (store.get_world_meta(ACTIVE) or {}).get(account_id)


def set_active(store: WorldStore, account_id: str, character_id: str | None) -> None:
    heroes = dict(store.get_world_meta(ACTIVE) or {})
    if character_id:
        heroes[account_id] = character_id
    else:
        heroes.pop(account_id, None)
    store.set_world_meta(ACTIVE, heroes)


def forget_hero(store: WorldStore, character_id: str) -> None:
    """A deleted hero takes their adventure with them."""
    heroes = {a: h for a, h in (store.get_world_meta(ACTIVE) or {}).items() if h != character_id}
    store.set_world_meta(ACTIVE, heroes)
    parties.forget(store, character_id)
    store.forget_adventure(character_id)


def split_legacy(store: WorldStore, host_id: str) -> None:
    """Turn an older world's single adventure into its hero's own, once.

    The world keeps a fresh start of its own (the starting hex and the fog around it),
    which every new hero begins from.
    """
    if store.get_world_meta(MIGRATED):
        return
    play = store.get_world_meta("play")
    if play and play.get("character_id"):
        hero_id = play["character_id"]
        hero = store.get_character(hero_id) or {}
        for key in SCOPED_META:
            if store.get_world_meta(key) is not None:
                store.move_meta(key, scoped_key(key, hero_id))
        store.adopt_messages(hero_id)
        set_active(store, hero.get("account_id") or host_id, hero_id)
    _reset_world_start(store)
    store.set_world_meta(MIGRATED, True)


def _reset_world_start(store: WorldStore) -> None:
    start = store.get_world_meta("start") or {}
    size = store.get_world_meta("map_size")
    if start.get("hex"):
        store.set_world_meta("party", {"hex": start["hex"]})
        if size and store.get_world_meta("revealed") is None:
            store.set_world_meta(
                "revealed", reveal_around((size["cols"], size["rows"]), tuple(start["hex"]), REVEAL_RADIUS)
            )


def enter(store: WorldStore, account_id: str, host_id: str) -> str:
    """Make this request about the account's active hero: their own adventure, or their
    party's. Returns the hero id ("" for none)."""
    split_legacy(store, host_id)
    hero = active_hero(store, account_id) or ""
    if hero and not store.get_character(hero):
        set_active(store, account_id, None)
        hero = ""
    act_as(store, hero)
    return hero


def act_as(store: WorldStore, hero_id: str) -> str:
    """This request acts as this hero, in whatever adventure they're in. Returns that adventure."""
    adventure = parties.adventure_of(store, hero_id) if hero_id else ""
    HERO.set(hero_id)
    ADVENTURE.set(adventure)
    return adventure


@contextmanager
def playing(hero_id: str) -> Iterator[None]:
    """Run some code inside one adventure (a hero's own, or a party's by its leader's id)."""
    token = ADVENTURE.set(hero_id)
    try:
        yield
    finally:
        ADVENTURE.reset(token)


def heroes_of(store: WorldStore, account_id: str, host_id: str) -> list[dict[str, Any]]:
    """An account's heroes in this world (older heroes belong to the host)."""
    return [
        c for c in store.list_characters(owner="player")
        if (c.get("account_id") or host_id) == account_id
    ]


def summary(store: WorldStore, hero_id: str) -> dict[str, Any] | None:
    """Where a hero's adventure stands, for the hero picker; None if it hasn't begun."""
    play = store.get_world_meta(scoped_key("play", hero_id))
    if not play:
        return None
    return {"turn": play.get("turn", 0), "over": bool(play.get("over")), "mode": play.get("mode", "explore")}
