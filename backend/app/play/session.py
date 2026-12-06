"""A play session: the loop between the player, the AI DM and the game's rules.

Every action follows the same shape: the code settles anything with a number in it
(dice, damage, travel time, encounters), then the DM is told what happened and writes
the scene. State lives in the world's database (meta ``play``, ``party``, ``clock``,
``summary`` and the ``messages`` table), so a session survives a restart.
"""

from __future__ import annotations

import logging
import random
import re
from typing import Any

from app.llm.structured import LLMService
from app.play import combat as cmb
from app.play.dm import (
    DMTurn,
    check_label,
    check_modifier,
    dm_outcome,
    dm_turn,
    maybe_summarize,
)
from app.play.travel import Terrain, reveal_route, roll_encounter
from app.rules.dice import Dice
from app.storage.world_store import WorldStore
from app.worldgen.pipeline import NameMatcher

log = logging.getLogger(__name__)
DISCOVERABLE = ("npc", "settlement", "poi", "faction", "region")


class PlayError(ValueError):
    """The action isn't possible right now (shown to the player as is)."""


# ---- state -------------------------------------------------------------------


def get_play(store: WorldStore) -> dict[str, Any] | None:
    return store.get_meta("play")


def _require(store: WorldStore) -> tuple[dict[str, Any], dict[str, Any]]:
    play = get_play(store)
    if not play:
        raise PlayError("Start an adventure first")
    character = store.get_character(play["character_id"])
    if not character:
        raise PlayError("The character for this adventure was deleted")
    return play, character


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


def view(store: WorldStore, after_id: int = 0) -> dict[str, Any]:
    play = get_play(store)
    character = store.get_character(play["character_id"]) if play else None
    combat = play.get("combat") if play else None
    return {
        "active": bool(play),
        "play": play and {k: v for k, v in play.items() if k != "combat"},
        "character": character,
        "combat": combat_view(combat) if combat else None,
        "party": store.get_meta("party"),
        "clock": store.get_meta("clock") or {"day": 1},
        "messages": store.list_messages(after_id=after_id, limit=300),
    }


def combat_view(c: dict[str, Any]) -> dict[str, Any]:
    fight = cmb.Combat.from_dict(c)
    return {
        "id": fight.id,
        "round": fight.round,
        "status": fight.status,
        "current": fight.current.id if fight.status == "active" else None,
        "order": fight.order,
        "combatants": [
            {
                "id": x.id,
                "name": x.name,
                "side": x.side,
                "hp": x.hp,
                "max_hp": x.max_hp,
                "ac": x.ac,
                "initiative": x.initiative,
                "threat": x.threat,
                "alive": x.alive,
                "dodging": x.dodging,
                "attack_name": x.attack_name,
                "description": x.description,
            }
            for x in fight.combatants
        ],
    }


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


# ---- starting ------------------------------------------------------------------


def start(
    store: WorldStore, character_id: str, restart: bool = False
) -> dict[str, Any]:
    character = store.get_character(character_id)
    if not character:
        raise PlayError("No such character")
    if get_play(store) and not restart:
        raise PlayError("An adventure is already under way in this world")
    store.clear_messages()
    store.set_meta("summary", None)
    start_meta = store.get_meta("start") or {}
    if start_meta.get("hex"):
        store.set_meta("party", {"hex": start_meta["hex"]})
    store.set_meta("clock", {"day": 1})
    opening = store.get_meta("opening") or {}
    hooks = [h["title"] for h in opening.get("hooks", [])][:3]
    store.add_message(
        "dm",
        opening.get("narration") or "Your adventure begins.",
        {"title": opening.get("title", ""), "hooks": opening.get("hooks", [])},
        0,
    )
    character["hp"] = character["max_hp"]
    character["location"] = {
        "settlement_id": start_meta.get("settlement_id"),
        "hex": start_meta.get("hex"),
    }
    _save_character(store, character)
    store.set_meta(
        "play",
        {
            "character_id": character_id,
            "turn": 0,
            "mode": "explore",
            "pending_check": None,
            "combat": None,
            "suggestions": hooks,
        },
    )
    if start_meta.get("settlement_id"):
        store.set_lore_discovered(start_meta["settlement_id"])
    store.log_event("play_started", {"character_id": character_id})
    return view(store)


# ---- applying a DM turn ------------------------------------------------------------


def _apply_turn(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    turn: DMTurn,
    dice: Dice,
    *,
    allow_check: bool,
    allow_combat: bool,
) -> cmb.Combat | None:
    """Store the DM's narration and act on its requests. Returns a fight that just started."""
    data: dict[str, Any] = {}
    play["pending_check"] = None
    if allow_check and turn.needs_check:
        skill = turn.check.skill.value
        play["pending_check"] = {
            "skill": skill,
            "label": check_label(skill),
            "dc": turn.check.dc,
            "reason": turn.check.reason,
            "mode": turn.check.mode.value,
            "modifier": check_modifier(character, skill),
        }
        data["check"] = play["pending_check"]
    store.add_message("dm", turn.narration, data, play["turn"])
    discover(store, turn.names_used, turn.narration, play["turn"])
    play["suggestions"] = [s for s in turn.suggestions if s][:3]
    if (
        allow_combat
        and turn.start_combat
        and turn.enemies
        and not play["pending_check"]
    ):
        specs = [e.model_dump(mode="json") for e in turn.enemies]
        fight = cmb.start_combat(dice, _combat_sheet(store, character), specs)
        play["mode"] = "combat"
        play["suggestions"] = []
        names = ", ".join(c.name for c in fight.combatants if c.side == "enemy")
        store.add_message(
            "combat", f"Combat! You face {names}.", {"event": "start"}, play["turn"]
        )
        _log_combat(store, play, fight, 0)
        _sync_hp(character, fight)
        play["combat"] = fight.to_dict()
        return fight
    return None


def _log_combat(
    store: WorldStore, play: dict[str, Any], fight: cmb.Combat, start_at: int
) -> None:
    for entry in fight.log[start_at:]:
        store.add_message("combat", cmb.describe_log_entry(entry), entry, play["turn"])


def _sync_hp(character: dict[str, Any], fight: cmb.Combat) -> None:
    pc = next(c for c in fight.combatants if c.character_id == character["id"])
    character["hp"] = pc.hp


async def _end_combat(
    llm: LLMService,
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: cmb.Combat,
) -> None:
    """Settle the fight's results in code, then let the DM narrate the aftermath."""
    foes = ", ".join(c.name for c in fight.combatants if c.side == "enemy")
    if fight.status == "victory":
        xp = fight.xp_total
        character["xp"] = int(character.get("xp", 0)) + xp
        result = f"Victory. You gain {xp} XP."
        task = (
            f"The player won the fight against {foes}. They have {character['hp']}/{character['max_hp']} HP left. "
            "Narrate the aftermath in one or two paragraphs: the fallen foes, what can be seen or searched. "
            "Do not give items or gold."
        )
    elif fight.status == "defeat":
        lost = int(character.get("gold", 0)) // 2
        character["gold"] = int(character.get("gold", 0)) - lost
        character["hp"] = 1
        result = f"Defeat. You are left for dead with 1 HP{f' and robbed of {lost} gold' if lost else ''}."
        task = (
            f"The player was beaten by {foes} and left for dead, robbed of {lost} gold. Narrate them coming to "
            "later, hurt but alive, and what they find around them."
        )
    else:
        result = "You escape."
        task = f"The player fled from the fight with {foes} and got away. Narrate the escape and where they end up nearby."
    store.add_message(
        "combat", result, {"event": "end", "status": fight.status}, play["turn"]
    )
    play["mode"] = "explore"
    play["combat"] = None
    _save_character(store, character)
    store.set_meta("play", play)
    store.log_event(
        "combat_ended",
        {
            "status": fight.status,
            "xp": fight.xp_total if fight.status == "victory" else 0,
        },
    )
    outcome = await dm_outcome(llm, store, character, _party_hex(store), task)
    store.add_message("dm", outcome.narration, {}, play["turn"])
    discover(store, outcome.names_used, outcome.narration, play["turn"])
    play["suggestions"] = [s for s in outcome.suggestions if s][:3]


async def _finish(
    llm: LLMService, store: WorldStore, play: dict[str, Any], character: dict[str, Any]
) -> dict[str, Any]:
    _save_character(store, character)
    store.set_meta("play", play)
    try:
        await maybe_summarize(llm, store)
    except Exception:  # a failed summary must not lose the turn; it's retried next time
        log.warning("Couldn't update the story summary", exc_info=True)
    return view(store)


# ---- player actions --------------------------------------------------------------


async def act(
    llm: LLMService, dice: Dice, store: WorldStore, text: str
) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("You're in a fight: attack, dodge or flee")
    text = text.strip()
    task = (
        f'The player says: "{text}"\n'
        "Respond as the DM. If the outcome is uncertain, set needs_check and stop before the result."
    )
    if play.get("pending_check"):
        task += f" (They chose not to attempt: {play['pending_check']['reason']}.)"
    turn = await dm_turn(llm, store, character, _party_hex(store), task)
    play["turn"] += 1
    store.add_message("player", text, {}, play["turn"])
    fight = _apply_turn(
        store, play, character, turn, dice, allow_check=True, allow_combat=True
    )
    if fight and fight.status != "active":
        await _end_combat(llm, store, play, character, fight)
    return await _finish(llm, store, play, character)


async def roll_check(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    play, character = _require(store)
    check = play.get("pending_check")
    if not check:
        raise PlayError("There's no check to roll")
    mod = check_modifier(character, check["skill"])
    roll = dice.d20(
        mod,
        advantage=check["mode"] == "advantage",
        disadvantage=check["mode"] == "disadvantage",
    )
    natural = roll.total - mod
    success = roll.total >= check["dc"]
    mode = f" with {check['mode']}" if check["mode"] != "normal" else ""
    verdict = "Success" if success else "Failure"
    text = f"{check['label']} check{mode} (DC {check['dc']}) to {check['reason']}: {roll.detail}. {verdict}."
    play["turn"] += 1
    store.add_message(
        "roll",
        text,
        {
            "roll": roll.to_dict(),
            "check": check,
            "success": success,
            "natural": natural,
        },
        play["turn"],
    )
    store.log_event("check", {"check": check, "total": roll.total, "success": success})
    flavour = (
        " (a natural 20!)"
        if natural == 20
        else " (a natural 1)"
        if natural == 1
        else ""
    )
    task = (
        f"The player attempted to {check['reason']} and rolled {check['label']}: {roll.total} against DC {check['dc']}"
        f"{flavour}. The attempt is a {'SUCCESS' if success else 'FAILURE'}. Narrate exactly that outcome. "
        "Do not ask for another check now."
    )
    turn = await dm_turn(llm, store, character, _party_hex(store), task)
    fight = _apply_turn(
        store, play, character, turn, dice, allow_check=False, allow_combat=True
    )
    if fight and fight.status != "active":
        await _end_combat(llm, store, play, character, fight)
    return await _finish(llm, store, play, character)


async def combat_action(
    llm: LLMService, dice: Dice, store: WorldStore, action: str, target_id: str | None
) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] != "combat" or not play.get("combat"):
        raise PlayError("You aren't in a fight")
    fight = cmb.Combat.from_dict(play["combat"])
    before = len(fight.log)
    flee_bonus = max(
        character["skills"].get("Athletics", 0),
        character["skills"].get("Acrobatics", 0),
    )
    cmb.player_action(dice, fight, action, target_id, flee_bonus=flee_bonus)  # type: ignore[arg-type]
    play["turn"] += 1
    _log_combat(store, play, fight, before)
    _sync_hp(character, fight)
    play["combat"] = fight.to_dict()
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight)
    return await _finish(llm, store, play, character)


def route_preview(store: WorldStore, dest: list[int]) -> dict[str, Any]:
    _require(store)
    _, route = _plan(store, dest)
    return {**route.to_dict(), "destination": _place_name(store, dest)}


def _plan(store: WorldStore, dest: list[int]):
    here = _party_hex(store)
    if not here:
        raise PlayError("The party isn't on the map")
    revealed = {tuple(h) for h in store.get_meta("revealed") or []}
    if tuple(dest) not in revealed:
        raise PlayError("You can only travel to places you've seen on the map")
    terrain = Terrain(store.load_map(), store.get_meta("map_size"))
    route = terrain.route(tuple(here), tuple(dest))
    if route is None:
        raise PlayError(
            "There's no way to get there on foot"
            if tuple(here) != tuple(dest)
            else "You're already there"
        )
    return terrain, route


def _place_name(store: WorldStore, hex_: list[int]) -> str | None:
    for kind in ("settlement", "poi"):
        for e in store.list_entities(kind):
            if e["data"].get("hex") == list(hex_):
                return e["name"]
    return None


async def travel(
    llm: LLMService,
    dice: Dice,
    store: WorldStore,
    dest: list[int],
    rng: random.Random | None = None,
) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("You can't travel in the middle of a fight")
    terrain, route = _plan(store, dest)
    regions = {e["id"]: e for e in store.list_entities("region")}
    danger = {rid: int(e["data"].get("danger_level", 2)) for rid, e in regions.items()}
    encounter = roll_encounter(rng or random.Random(), terrain, route, danger)
    stop = encounter["index"] if encounter else len(route.path) - 1
    path = route.path[: stop + 1]
    days = encounter["day"] if encounter else route.days
    size = store.get_meta("map_size")
    store.set_meta(
        "revealed", reveal_route(size, path, store.get_meta("revealed") or [])
    )
    end = list(path[-1])
    store.set_meta("party", {"hex": end})
    clock = store.get_meta("clock") or {"day": 1}
    clock["day"] = int(clock.get("day", 1)) + days
    store.set_meta("clock", clock)

    origin = _place_name(store, list(route.path[0])) or "the wilds"
    target = _place_name(store, list(dest)) or "the spot you picked"
    here_name = _place_name(store, end)
    settlement = next(
        (e for e in store.list_entities("settlement") if e["data"].get("hex") == end),
        None,
    )
    character["location"] = {
        "settlement_id": settlement["id"] if settlement else None,
        "hex": end,
    }
    through = ", ".join(regions[r]["name"] for r in route.regions if r in regions)

    # Places passed on the way go into the codex.
    on_path = {tuple(p) for p in path}
    for kind in ("settlement", "poi"):
        for e in store.list_entities(kind):
            h = e["data"].get("hex")
            if h and tuple(h) in on_path:
                store.set_lore_discovered(e["id"])
    for r in route.regions:
        store.set_lore_discovered(r)

    play["turn"] += 1
    play["pending_check"] = None
    day_word = "day" if days == 1 else "days"
    if encounter:
        region = regions.get(encounter["region_id"] or "")
        where = region["name"] if region else "the wilds"
        summary = f"You set out from {origin} for {target}. On day {encounter['day']}, in {where}, trouble finds you."
        task = (
            f"The party travelled from {origin} towards {target} through {through or 'the wilds'}. On day "
            f"{encounter['day']} of the journey, in {where} (danger {encounter['danger']}/5), they meet hostile "
            "creatures or people that fit this region. Describe the ambush or confrontation and start combat "
            "with fitting foes; a more dangerous region means tougher foes."
        )
    else:
        summary = f"You travel {days} {day_word} from {origin} to {target}" + (
            f" through {through}." if through else "."
        )
        task = (
            f"The party travelled {days} {day_word} from {origin} through {through or 'the countryside'} and arrived at "
            f"{here_name or 'their destination in the open country'}. Briefly describe the journey, then the arrival "
            "and what they see first."
        )
    store.add_message(
        "travel",
        summary,
        {"path": [list(p) for p in path], "days": days, "encounter": bool(encounter)},
        play["turn"],
    )
    store.log_event(
        "travel",
        {
            "from": list(route.path[0]),
            "to": end,
            "days": days,
            "encounter": bool(encounter),
        },
    )
    turn = await dm_turn(llm, store, character, end, task)
    fight = _apply_turn(
        store,
        play,
        character,
        turn,
        dice,
        allow_check=not encounter,
        allow_combat=bool(encounter),
    )
    if fight and fight.status != "active":
        await _end_combat(llm, store, play, character, fight)
    return await _finish(llm, store, play, character)


def long_rest(store: WorldStore) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("You can't rest during a fight")
    healed = character["max_hp"] - character["hp"]
    character["hp"] = character["max_hp"]
    clock = store.get_meta("clock") or {"day": 1}
    clock["day"] = int(clock.get("day", 1)) + 1
    store.set_meta("clock", clock)
    play["turn"] += 1
    play["pending_check"] = None
    note = f" and recover {healed} HP" if healed else ""
    store.add_message(
        "rest",
        f"You take a long rest{note}. Morning of day {clock['day']}.",
        {"healed": healed},
        play["turn"],
    )
    _save_character(store, character)
    store.set_meta("play", play)
    store.log_event("long_rest", {"healed": healed, "day": clock["day"]})
    return view(store)
