"""The shared parts of a play session: the play state, the acting hero and party, the view.

Part of the play session (see ``app.play.session``, which re-exports every name)."""

from __future__ import annotations

import copy

import logging
import re
from typing import Any
from app.play import clock as clk
from app.play import quests as qst
from app.play import naval
from app.play import building as bld
from app.play import guilds as gld
from app.play import manpower as mp_
from app.worldgen.settings import addon_on
from app.play import reputation as rep_
from app.play import squires as sq_
from app.play import world as wld
from app.play import parties as pty
from app.art import gallery
from app.play.cards import decks as cdecks
from app.play.cards import engine as ceng
from app.play.cards import fight as cfight
from app.play import upkeep as upkeep_
from app.characters import subclass as sub_
from app.rules import leveling as lvl
from app.rules.character import hp_scale
from app.storage.world_store import ADVENTURE, WorldStore
from app.worldgen.pipeline import NameMatcher
from app.play.hubs import hero as _hero


log = logging.getLogger(__name__)


DISCOVERABLE = ("npc", "settlement", "poi", "faction", "region")


class PlayError(ValueError):
    """The action isn't possible right now (shown to the player as is)."""


# ---- state -------------------------------------------------------------------


def _times(sheet: dict[str, Any]) -> str:
    """' ×4' after a healing roll on the card-fight HP scale, so the sum adds up."""
    k = hp_scale(sheet)
    return f" ×{k}" if k > 1 else ""


def get_play(store: WorldStore) -> dict[str, Any] | None:
    return store.get_meta("play")


def _require(store: WorldStore, road: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    """The adventure's play state and the acting hero. Refused while the party is on the
    road (a journey runs in real time), unless ``road`` says the caller handles that."""
    play = get_play(store)
    if not play:
        raise PlayError("Start an adventure first")
    if play.get("over"):
        raise PlayError("This story has ended. Begin again with another hero.")
    if play.get("journey") and not road:
        import time

        left = max(0, round(float(play["journey"]["arrive_at"]) - time.time()))
        raise PlayError(f"You're on the road ({left} seconds to go)" if left else "You've reached the end of the road")
    hero_id = pty.acting_hero(store, ADVENTURE.get()) or play["character_id"]
    character = store.get_character(hero_id)
    if not character:
        raise PlayError("The character for this adventure was deleted")
    back = sq_.settle(character)  # a squire home from an errand
    for line in back:
        store.add_message("squire", line, {}, int(play.get("turn", 0)))
    built = bld.settle(store, character, int(clk.read(store)["day"])) if character.get("id") else []
    if bld.mine(store, character["id"]):
        built += gld.settle_cities(store, character, int(clk.read(store)["day"]))
    for line in built:
        store.add_message("building", line, {}, int(play.get("turn", 0)))
    days = upkeep_.collect(store, character)  # the days since: wages, rent, income
    work = mp_.settle(store, character, int(clk.read(store)["day"])) if character.get("manpower") else []
    for line in work:
        store.add_message("manpower", line, {}, int(play.get("turn", 0)))
    if days or back or work or built:
        _save_character(store, character)
    return play, character


def _fellows(store: WorldStore, character: dict[str, Any]) -> list[dict[str, Any]]:
    """Other players' heroes in this party (each keeps their own sheet)."""
    out = []
    for hero_id in pty.players(store, ADVENTURE.get()):
        if hero_id != character["id"]:
            hero = store.get_character(hero_id)
            if hero and not hero.get("dead"):
                out.append(hero)
    return out


def _party(store: WorldStore, play: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Companions travelling with the player (up to two)."""
    out = []
    for cid in (play or {}).get("companions", []):
        c = store.get_character(cid)
        if c and c.get("companion", {}).get("status") == "active":
            out.append(c)
    return out


def _benched(store: WorldStore, play: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Companions left at camp (rework stage 14)."""
    out = []
    for cid in (play or {}).get("companions", []):
        c = store.get_character(cid)
        if c and c.get("companion", {}).get("status") == "benched":
            out.append(c)
    return out


def _companion_view(c: dict[str, Any]) -> dict[str, Any]:
    from app.play import approval as apv
    from app.play.cards import bonds

    deeds = apv.deeds(copy.deepcopy(c))
    return {**c, "card_power": cdecks.power_of(c), "deeds": deeds,
            "bond_card": bonds.tier(int(c["companion"].get("approval", 0)))}  # fmt: skip


def _save_character(store: WorldStore, character: dict[str, Any]) -> None:
    data = {
        k: v
        for k, v in character.items()
        if k not in ("id", "owner", "name", "created_at")
    }
    store.put_character(
        character["name"], data, owner=character["owner"], character_id=character["id"]
    )


def _party_hex(store: WorldStore) -> list[int] | None:
    return (store.get_meta("party") or {}).get("hex")


def _combat_sheet(store: WorldStore, character: dict[str, Any]) -> dict[str, Any]:
    """Characters made before stage 5 lack their class role; look it up."""
    if character.get("class_role"):
        return character
    klass = store.get_entity(character["class"]["id"]) or {"data": {}}
    return {
        **character,
        "class_role": klass["data"].get("role", "martial"),
        "primary_abilities": klass["data"].get("primary_abilities", []),
    }


def _delve_view(d: dict[str, Any] | None) -> dict[str, Any] | None:
    from app.play import delves as dlv

    return dlv.view(d)


def _challenge_view(ch: dict[str, Any] | None) -> dict[str, Any] | None:
    from app.play import challenge as chl

    return chl.view(ch)


def view(store: WorldStore, after_id: int = 0) -> dict[str, Any]:
    play = get_play(store)
    adventure = ADVENTURE.get()
    hero_id = (pty.acting_hero(store, adventure) or play["character_id"]) if play else None
    character = store.get_character(hero_id) if hero_id else None
    if character and upkeep_.collect(store, character):  # the days since: wages, rent, income
        _save_character(store, character)
    combat = play.get("combat") if play else None
    return {
        "at_vesperfall": bool(play and _party_hex(store) and _party_hex(store) == (store.get_meta("start") or {}).get("hex")),
        "active": bool(play),
        "adventure": adventure,
        "players": [
            {**{k: h.get(k) for k in ("id", "name", "level", "hp", "max_hp", "armor_class")}, "card_power": cdecks.power_of(h)}
            for h in (_fellows(store, character) if character else [])
        ],
        "play": play and {k: v for k, v in play.items() if k != "combat"}
        | {"challenge": _challenge_view(play.get("challenge")), "delve": _delve_view(play.get("delve"))},
        "character": _hero._with_gear_notes(character),
        "combat": card_view(combat, character, store) if combat else None,
        "party": store.get_meta("party"),
        "companions": [_companion_view(c) for c in _party(store, play)] if play else [],
        "benched": [_companion_view(c) for c in _benched(store, play)] if play else [],
        "candidate": store.get_character(play["candidate_id"])
        if play and play.get("candidate_id")
        else None,
        "clock": clk.read(store),
        "journey": _road(play),
        "upkeep": upkeep_.daily(store, character) if character else None,
        "addons": [a for a in ((store.get_meta("settings") or {}).get("addons") or []) if addon_on(store, a)],
        "long_rest_ready": _hero.long_rest_ready(store),
        "short_rests_left": _hero.short_rests_left(store),
        "leveling": {**lvl.status(character), "subclass_due": sub_.due(character)} if character else None,
        "card_power": cdecks.power_of(character),
        "recap": (store.get_meta("summary") or {}).get("text") if play else None,
        "quests": qst.visible(store) if play else [],
        "titles": rep_.titles(store) if play else [],
        "wanted": rep_.wanted_by(store) if play else [],
        "news_count": len(wld.news(store)) if play else 0,
        "messages": store.list_messages(after_id=after_id, limit=300),
    }


def _road(play: dict[str, Any] | None) -> dict[str, Any] | None:
    from app.play.hubs import travel as _travel

    return _travel.on_road(play)


def fight_busy(play: dict[str, Any]) -> str:
    """Why the story waits: there's a fight on."""
    return "You're in a fight: play your cards, end your turn or flee"


def card_view(battle: dict[str, Any], character: dict[str, Any] | None, store: WorldStore | None = None) -> dict[str, Any]:
    """A card fight as this hero's player sees it (their own hand only), with pictures."""
    me = cfight.CardFight(battle).hero_of(character["id"]) if character else None
    out = ceng.view(battle, me["id"] if me else None)
    out["me"] = me["id"] if me else None
    if battle.get("naval"):
        out["naval"] = {**battle["naval"], "boardable": [f["id"] for f in naval.boardable(battle)]}
    if store is not None and not battle.get("vesper"):
        gallery.dress_foes(store, [f for f in out["fighters"] if f["side"] == "foe"])
        gallery.dress_cards(store, [c for f in out["fighters"] for c in f.get("hand") or []])
    return out


# ---- discovery ---------------------------------------------------------------


def discover(store: WorldStore, names: list[str], text: str, turn: int) -> list[str]:
    """Reveal codex entries for established things the DM brought into the story."""
    entities = [e for kind in DISCOVERABLE for e in store.list_entities(kind)]
    matcher = NameMatcher({e["name"]: e["id"] for e in entities})
    ids = {i for i in (matcher.match(n) for n in names) if i}
    lowered = text.lower()
    for e in entities:
        if len(e["name"]) >= 4 and re.search(
            rf"\b{re.escape(e['name'].lower())}\b", lowered
        ):
            ids.add(e["id"])
    found = []
    by_id = {e["id"]: e for e in entities}
    for entity_id in sorted(ids):
        if store.set_lore_discovered(entity_id):
            found.append(by_id[entity_id]["name"])
    if found:
        store.add_message(
            "discovery",
            "New in your codex: " + ", ".join(found),
            {"names": found},
            turn,
        )
    return found
