"""A play session: the loop between the player, the AI DM and the game's rules.

Every action follows the same shape: the code settles anything with a number in it
(dice, damage, travel time, encounters), then the DM is told what happened and writes
the scene. State lives in the world's database (meta ``play``, ``party``, ``clock``,
``summary`` and the ``messages`` table), so a session survives a restart.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import time
import uuid
from typing import Any

from app.llm.client import LLMError
from app.llm.structured import LLMService
from app.play import clock as clk
from app.play import loot as loot_
from app.play import companion as comp
from app.play import quests as qst
from app.play import armies as arm
from app.play import artifacts as arts
from app.play import naval
from app.play import ships as ships_
from app.play import building as bld
from app.play import guilds as gld
from app.play import manpower as mp_
from app.worldgen.settings import addon_on
from app.play import renown as ren
from app.play import reputation as rep_
from app.play import squires as sq_
from app.play import shop
from app.play import world as wld
from app.play import parties as pty
from app.play import narrate as nar
from app.play import grind as grd
from app.play import bosses
from app.play import relics as rel
from app.play import rations as food
from app.play import pets as pet_
from app.play import mounts as mnt
from app.art import gallery
from app.play import board as brd
from app.play.cards import catalog as cat
from app.play.cards import building as cbuild
from app.play.cards import decks as cdecks
from app.play.cards import gimmicks as cgm
from app.play.cards import rewards as crw
from app.play.cards import engine as ceng
from app.play.cards import fight as cfight
from app.play.cards.foes import DIFFICULTY as DIFFICULTIES
from app.play import upkeep as upkeep_
from app.play.cards import statuses as cst
from app.rules import rulebook
from app.play.cards import style as cstyle
from app.play.dm import (
    DMTurn,
    RepChange,
    check_label,
    check_modifier,
    dm_aftermath,
    dm_camp,
    dm_round,
    dm_scene,
    dm_turn,
    maybe_summarize,
)
from app.play.travel import Terrain, plan_ambush, reveal_route, roll_encounter
from app.characters import powers as pw
from app.characters import subclass as sub_
from app.rules import abilities as abl
from app.rules import items as itm
from app.rules import leveling as lvl
from app.rules.character import hp_scale
from app.rules.dice import Dice
from app.storage.world_store import ADVENTURE, WorldStore
from app.worldgen import people as ppl
from app.worldgen import statuses as wst
from app.worldgen.pipeline import NameMatcher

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
    cstyle.settle(store)
    play = store.get_meta("play")
    if play and play.get("combat") and not cfight.is_cards(play["combat"]):
        # A classic dice fight from before card fights took over: it breaks off.
        play["combat"] = None
        play["mode"] = "explore"
        store.set_meta("play", play)
        store.add_message(
            "combat", "The old fight breaks off: from now on every fight is played with cards.", {"event": "end"}, play["turn"]
        )
    return play


def _require(store: WorldStore) -> tuple[dict[str, Any], dict[str, Any]]:
    play = get_play(store)
    if not play:
        raise PlayError("Start an adventure first")
    if play.get("over"):
        raise PlayError("This story has ended. Rewind from Saves, or begin again with another hero.")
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
    adventure = ADVENTURE.get()
    hero_id = (pty.acting_hero(store, adventure) or play["character_id"]) if play else None
    character = store.get_character(hero_id) if hero_id else None
    if character and upkeep_.collect(store, character):  # the days since: wages, rent, income
        _save_character(store, character)
    combat = play.get("combat") if play else None
    return {
        "active": bool(play),
        "adventure": adventure,
        "players": [
            {**{k: h.get(k) for k in ("id", "name", "level", "hp", "max_hp", "armor_class")}, "card_power": cdecks.power_of(h)}
            for h in (_fellows(store, character) if character else [])
        ],
        "play": play and {k: v for k, v in play.items() if k != "combat"},
        "character": _with_gear_notes(character),
        "combat": card_view(combat, character, store) if combat else None,
        "party": store.get_meta("party"),
        "companions": [{**c, "card_power": cdecks.power_of(c)} for c in _party(store, play)] if play else [],
        "candidate": store.get_character(play["candidate_id"])
        if play and play.get("candidate_id")
        else None,
        "clock": clk.read(store),
        "upkeep": upkeep_.daily(store, character) if character else None,
        "addons": [a for a in ((store.get_meta("settings") or {}).get("addons") or []) if addon_on(store, a)],
        "long_rest_ready": long_rest_ready(store),
        "short_rests_left": short_rests_left(store),
        "leveling": {**lvl.status(character), "subclass_due": sub_.due(character)} if character else None,
        "card_power": cdecks.power_of(character),
        "recap": (store.get_meta("summary") or {}).get("text") if play else None,
        "quests": qst.visible(store) if play else [],
        "titles": rep_.titles(store) if play else [],
        "wanted": rep_.wanted_by(store) if play else [],
        "news_count": len(wld.news(store)) if play else 0,
        "messages": store.list_messages(after_id=after_id, limit=300),
    }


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
    if store is not None:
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


# ---- starting ------------------------------------------------------------------


async def start(
    llm: LLMService,
    store: WorldStore,
    character_id: str,
    restart: bool = False,
    difficulty: str = "normal",
    permadeath: bool = False,
) -> dict[str, Any]:
    character = store.get_character(character_id)
    if not character:
        raise PlayError("No such character")
    if character.get("dead"):
        raise PlayError(f"{character['name']} is dead. Their story is over.")
    if pty.party_of(store, character_id):
        raise PlayError("Leave your party before starting a new story")
    if get_play(store) and not restart:
        raise PlayError("An adventure is already under way in this world")
    if "powers" not in character:  # heroes made before spells and abilities existed
        character.update(_combat_sheet(store, character))
        await pw.setup_powers(llm, store, character)
        _save_character(store, character)
    store.clear_messages()
    store.set_meta("summary", None)
    store.set_meta("quests", [])
    start_meta = store.get_meta("start") or {}
    if start_meta.get("hex"):
        store.set_meta("party", {"hex": start_meta["hex"]})
    if store.get_meta("clock") is None:  # the world's clock: one hero starting doesn't reset it
        store.set_meta("clock", {"day": 1})
    opening = store.get_meta("opening") or {}
    hooks = [hook_action(h) for h in opening.get("hooks", [])][:3]
    store.add_message(
        "dm",
        opening.get("narration") or "Your adventure begins.",
        {"title": opening.get("title", ""), "hooks": opening.get("hooks", [])},
        0,
    )
    character["hp"] = character["max_hp"]
    if not character.get("inventory") and not character.get("kit_given"):
        character.update(_combat_sheet(store, character))  # heroes made before stage 6
        itm.starting_kit(character)
    character["kit_given"] = True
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
            "difficulty": difficulty if difficulty in DIFFICULTIES else "normal",
            "permadeath": bool(permadeath),
            "over": False,
        },
    )
    if start_meta.get("settlement_id"):
        store.set_lore_discovered(start_meta["settlement_id"])
    store.log_event("play_started", {"character_id": character_id})
    return view(store)


def hook_action(hook: dict[str, Any]) -> str:
    """A suggestion chip for an opening hook, worded as something to do."""
    action = (hook.get("action") or "").strip()
    return action or f"Look into {hook['title']}"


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
) -> cfight.CardFight | None:
    """Store the DM's narration and act on its requests. Returns a fight that just started."""
    data: dict[str, Any] = {}
    play["pending_check"] = None
    if allow_check and turn.needs_check:
        skill = turn.check.skill.value
        roller = _roller(store, character, getattr(turn.check, "roller", ""))
        play["pending_check"] = {
            "skill": skill,
            "label": check_label(skill),
            "dc": turn.check.dc,
            "reason": turn.check.reason,
            "mode": turn.check.mode.value,
            "modifier": check_modifier(roller, skill),
            "hero": roller["id"],
            "name": roller["name"],
        }
        data["check"] = play["pending_check"]
    store.add_message("dm", turn.narration, data, play["turn"])
    _meet(store, play, character, turn.new_people)
    discover(store, [], turn.narration, play["turn"])
    play["suggestions"] = suggest(store, character, turn.suggestions)
    _take_items(store, play, character, turn.items_found, "found")
    _react(store, play, getattr(turn, "companions", None))
    _reputation(store, play, turn.reputation, character)
    _quest_progress(store, play, character, turn.quest_updates)
    if turn.quest_offer:
        qst.offer(store, turn.quest_offer, int(character.get("level", 1)), play["turn"])
    if (
        allow_combat
        and turn.start_combat
        and turn.enemies
        and not play["pending_check"]
    ):
        specs = foe_specs(store, [e.model_dump(mode="json") for e in turn.enemies])
        fight = _new_fight(store, play, character, specs, dice)
        _open_fight(store, play, character, fight)
        return fight
    return None


def foe_specs(store: WorldStore, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fill in what the DM left out about its foes: a foe the world already knows (one of
    a region's) brings its own attack, range and look; others get plain defaults."""
    known = [f for r in store.list_entities("region") for f in r["data"].get("foes") or [] if f.get("name")]
    matcher = NameMatcher({f["name"]: str(i) for i, f in enumerate(known)})
    out = []
    for spec in specs:
        hit = matcher.match(spec.get("name"))
        foe = known[int(hit)] if hit is not None else {}
        out.append(
            {
                **spec,
                "attack_name": spec.get("attack_name") or foe.get("attack_name") or "an attack",
                "ranged": bool(spec.get("ranged") or foe.get("ranged")),
                "description": spec.get("description") or foe.get("description") or "",
            }
        )
    return out


def suggest(store: WorldStore, character: dict[str, Any], from_dm: list[str]) -> list[str]:
    """The action chips: the DM's two, plus one from the game's own records, so the player
    always has a lead to follow (an active quest's place, or someone to talk to here)."""
    chips = [s.strip() for s in from_dm if s and s.strip()][:2]
    extra = ""
    here = (character.get("location") or {}).get("settlement_id")
    for q in qst.active(store):
        marker = q.get("marker") or {}
        place = marker.get("place")
        if place and marker.get("hex") != (character.get("location") or {}).get("hex"):
            extra = f"Head for {place} ({q['title']})"
            break
    if not extra and here:
        people = [
            n["name"]
            for n in store.list_entities("npc")
            if n["data"].get("settlement_id") == here and n["data"].get("status") != "dead"
        ]
        if people:
            turn = int((get_play(store) or {}).get("turn", 0))
            extra = f"Talk to {people[turn % len(people)]}"
    if extra and not any(extra.split(" (")[0].lower() in c.lower() for c in chips):
        chips.append(extra)
    return chips[:3]


def _roller(store: WorldStore, character: dict[str, Any], name: str) -> dict[str, Any]:
    """Which hero the DM asked to roll (the acting hero if it named no one we know)."""
    fellows = _fellows(store, character)
    if not fellows or not (name or "").strip():
        return character
    heroes = [character, *fellows]
    hero_id = NameMatcher({h["name"]: h["id"] for h in heroes}).match(name)
    return next((h for h in heroes if h["id"] == hero_id), character)


def _meet(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], people: list[Any]
) -> None:
    """People the DM named for the first time join the codex."""
    if people:
        where = (character.get("location") or {}).get("settlement_id")
        qst.meet_people(store, people, where, play["turn"])


def _quest_progress(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], updates: list[Any]
) -> None:
    """Tick off quest steps; a finished quest pays out to the hero and companions."""
    if not updates:
        return
    party = _party(store, play)
    _quests_closed(store, play, character, party, qst.apply_updates(store, updates, character, party, play["turn"]))


def _track_quests(store: WorldStore, play: dict[str, Any], character: dict[str, Any], event: str, **kw: Any) -> None:
    """Let the game tick typed quest steps (arrived, won a fight there, spoke to someone)."""
    if not qst.active(store):
        return
    party = _party(store, play)
    _quests_closed(store, play, character, party, qst.track(store, event, character, party, play["turn"], **kw))


def _quests_closed(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    party: list[dict[str, Any]],
    closed: list[dict[str, Any]],
) -> None:
    done = [q for q in closed if q["status"] == "completed"]
    if not done:
        return
    for fellow in _fellows(store, character):  # the whole party is paid
        for q in done:
            fellow["xp"] = int(fellow.get("xp", 0)) + int(q["reward"]["xp"])
            fellow["gold"] = int(fellow.get("gold", 0)) + int(q["reward"]["gold"])
        _save_character(store, fellow)
    for ally in party:
        _companion_levels(store, play, ally)
        _save_character(store, ally)
    ready = lvl.status(character)
    if ready["pending"]:
        store.add_message(
            "quest",
            f"You have enough experience to reach level {ready['level'] + 1}: level up when you're ready.",
            {"event": "level"},
            play["turn"],
        )


def _new_fight(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    specs: list[dict[str, Any]],
    dice: Dice,
) -> cfight.CardFight:
    """Deal the party in against the foes; the code sets how many foes there are."""
    return _new_card_fight(store, play, character, specs, dice)


def _new_card_fight(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    specs: list[dict[str, Any]],
    dice: Dice,
    foe_level: int | None = None,
) -> cfight.CardFight:
    """A card fight: every hero and companion brings the deck their sheet gives them.
    ``foe_level``: the foes' own level (a grind spot), not the party's."""
    rng = getattr(dice, "rng", None) or random.Random()
    fellows = _fellows(store, character)
    companions = _party(store, play)
    for sheet in (character, *fellows, *companions):
        if cstyle.fit(store, sheet) and sheet is not character:
            _save_character(store, sheet)
    heroes = [cdecks.fighter(_combat_sheet(store, character), "pc", "player")]
    heroes += [cdecks.fighter(_combat_sheet(store, s), f"pc{i + 2}", "player") for i, s in enumerate(fellows)]
    heroes += [cdecks.fighter(_combat_sheet(store, s), f"ally{i + 1}", "ai") for i, s in enumerate(companions)]
    helpers = []
    for n, sheet in enumerate((character, *fellows)):  # each hero's active pet comes along
        mine = pet_.active(sheet)
        if mine:
            helpers.append(pet_.fighter(mine, int(sheet.get("level", 1)), uid=f"pet{n + 1}"))
    friends = rep_.allies(store)
    if friends and rng.random() < rep_.ALLY_ODDS:
        name = f"A sworn blade of {friends[0]['faction']}"
        helpers.append(cdecks.helper(name, int(character.get("level", 1))))
    held = None  # foes kept inside the continent's levels (app/play/tiers.py)
    if foe_level is None:
        from app.play import tiers

        mine = [int(h.get("level", 1)) for h in heroes]
        held = tiers.travel_level(store, round(sum(mine) / len(mine)), _party_hex(store))
        foe_level = held
    battle = ceng.start_battle(
        rng,
        heroes,
        specs,
        difficulty=play.get("difficulty", "normal"),
        helpers=helpers,
        foe_level=foe_level,
        foe_hp=grd.reference_hp(foe_level) if foe_level else None,
        status_defs=wst.of(store),
    )
    if held:
        battle["continent_level"] = held
    return cfight.CardFight(battle)


def _new_naval_fight(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], event: dict[str, Any], dice: Dice
) -> cfight.CardFight:
    """Ship against ship (app/play/naval.py): each player's ship fights; companions are aboard."""
    rng = getattr(dice, "rng", None) or random.Random()
    sheets = [character, *[f for f in _fellows(store, character) if ships_.active(f)]]
    heroes = [naval.fighter(s, "pc" if i == 0 else f"pc{i + 1}") for i, s in enumerate(sheets)]
    level = max(1, round(sum(int(s.get("level", 1)) for s in sheets) / len(sheets)))
    battle = ceng.start_battle(
        rng, heroes, naval.foe_specs(event), difficulty=play.get("difficulty", "normal"),
        foe_level=level, foe_hp=grd.reference_hp(level), status_defs=wst.of(store),
    )  # fmt: skip
    battle["naval"] = {"kind": event["kind"], "by": event.get("by"),
                       "ships": {s["name"]: s.get("ship") for s in event["specs"]}}  # fmt: skip
    return cfight.CardFight(battle)


async def _end_naval(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], fight: cfight.CardFight, dice: Dice | None
) -> None:
    """Settle a fight at sea: hulls from the fight, then spoils or losses."""
    fellows = _fellows(store, character)
    sheets = [character, *fellows]
    naval.sync_hulls(fight.battle, sheets)
    kind = fight.battle["naval"]["kind"]
    if fight.status == "victory":
        xp = fight.xp_total
        dice = dice or Dice()
        gold = sum(dice.roll(LOOT_GOLD[c.threat]).total for c in fight.combatants if c.side == "enemy" and c.threat)
        for h in sheets:
            h["xp"] = int(h.get("xp", 0)) + rel.boosted(h, "xp", xp)
        for ally in _party(store, play):
            ally["xp"] = int(ally.get("xp", 0)) + xp
            _companion_levels(store, play, ally)
            _save_character(store, ally)
        character["gold"] = int(character.get("gold", 0)) + gold
        text = (f"The sea is yours. Everyone gains {xp} XP" + (f", and you haul in {gold} gold of wreckage." if gold else ".")
                if kind != "beast" else f"The thing sinks back into the deep. Everyone gains {xp} XP.")  # fmt: skip
    elif fight.status == "defeat":
        lost = 0
        for h in sheets:
            cut = int(h.get("gold", 0)) // 4
            lost += cut
            h["gold"] = int(h.get("gold", 0)) - cut
            ship = ships_.active(h)
            if ship:
                ship["hull"] = 1
        text = (f"Your fleet strikes its colours. They take {lost} gold and leave your ships drifting, barely afloat."
                if kind != "beast" else "Battered half to splinters, your ships limp away from the thing in the water.")  # fmt: skip
    else:
        text = "You crowd on sail and leave them in your wake."
    for f in fellows:
        _save_character(store, f)
    play["mode"] = "explore"
    play["combat"] = None
    play["turn"] += 1
    store.add_message("combat", text, {"event": "end", "status": fight.status, "naval": True}, play["turn"])
    store.log_event("combat_ended", {"status": fight.status, "naval": True})
    _save_character(store, character)
    store.set_meta("play", play)
    play["suggestions"] = suggest(store, character, [])


async def naval_board(llm: LLMService, dice: Dice, store: WorldStore, target_id: str) -> dict[str, Any]:
    """Board a battered enemy ship: the fight at sea ends and the party fights its crew."""
    play, character = _require(store)
    if play["mode"] != "combat" or not cfight.is_cards(play.get("combat")):
        raise PlayError("You aren't in a fight")
    fight = cfight.CardFight.from_dict(play["combat"])
    nav = fight.battle.get("naval")
    if not nav:
        raise PlayError("There's nothing to board")
    target = next((f for f in naval.boardable(fight.battle) if f["id"] == target_id), None)
    if not target:
        raise PlayError("Batter it down to half its hull first (monsters can't be boarded)")
    fellows = _fellows(store, character)
    naval.sync_hulls(fight.battle, [character, *fellows])
    for f in fellows:
        _save_character(store, f)
    play["combat"] = None
    play["mode"] = "explore"
    store.add_message("combat", f"Grapples fly: you board {target['name']}!", {"board": target["name"]}, play["turn"])
    board = _new_fight(store, play, character, naval.crew_specs(target, nav["kind"]), dice)
    base = next((v for k, v in (nav.get("ships") or {}).items() if k and target["name"].startswith(k)), None)
    board.battle["boarding"] = {"name": target["name"], "kind": nav["kind"], "ship": base}
    _open_fight(store, play, character, board)
    if board.status != "active":
        await _end_combat(llm, store, play, character, board, dice)
    return await _finish(llm, store, play, character)


def _guards(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], dice: Dice
) -> cfight.CardFight | None:
    """In a town that loathes the player, the watch comes for them (once a day)."""
    town = shop.settlement_here(store)
    day = int((store.get_meta("clock") or {}).get("day", 1))
    if (
        not town
        or play.get("mode") == "combat"
        or play.get("guards_day") == day
        or rep_.town_standing(store, town) > rep_.GUARDS_AT
    ):
        return None
    play["guards_day"] = day
    store.add_message(
        "reputation",
        f"The watch of {town['name']} recognises you. They draw steel.",
        {"change": -1, "guards": True},
        play["turn"],
    )
    specs = [
        {"name": "Town guard", "threat": "standard", "count": 3, "attack_name": "a halberd",
         "ranged": False, "description": f"The watch of {town['name']}."},
        {"name": "Guard crossbowman", "threat": "standard", "count": 1, "attack_name": "a crossbow",
         "ranged": True, "description": f"The watch of {town['name']}."},
    ]  # fmt: skip
    fight = _new_fight(store, play, character, specs, dice)
    _open_fight(store, play, character, fight)
    return fight


def _foe_roster(fight: cfight.CardFight) -> str:
    """'3 Ash wolves (snapping jaws)', as the DM must describe them."""
    counts: dict[str, list[Any]] = {}
    for c in fight.combatants:
        if c.side == "enemy":
            counts.setdefault(c.name, []).append(c)
    parts = []
    for name, group in counts.items():
        parts.append(
            f"{len(group)} x {name} ({group[0].attack_name}, {group[0].threat})"
        )
    return "; ".join(parts)


def _open_fight(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: cfight.CardFight,
) -> None:
    play["mode"] = "combat"
    play["suggestions"] = []
    _stop_training(store, "A fight breaks out!", character)
    names = ", ".join(c.name for c in fight.combatants if c.side == "enemy")
    store.add_message(
        "combat", f"Combat! You face {names}.", {"event": "start"}, play["turn"]
    )
    _log_combat(store, play, fight, 0)
    _sync_hp(store, character, fight)
    play["combat"] = fight.to_dict()


FIND_PRICE_LIMIT = 75  # a found item worth more than this is the DM getting generous


def _take_items(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    found: list[Any],
    source: str,
    rarities: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Add items the DM described, with stats from the item rules. Returns what was added."""
    added = []
    for i, f in enumerate(found[:2]):
        kind = getattr(f, "base", None)
        base = kind.value if kind is not None else itm.guess_base(f.name, f.description)
        rarity = (rarities or [])[i] if rarities and i < len(rarities) else "common"
        if source == "found" and itm.BASES[base]["price"] > FIND_PRICE_LIMIT:
            continue
        item = itm.add_item(
            character, itm.make_item(base, f.name, rarity, f.description, source=source, level=int(character.get("level", 1)))
        )
        added.append(item)
    if added:
        names = ", ".join(
            a["name"] + (f" ({a['rarity']})" if a["rarity"] != "common" else "")
            for a in added
        )
        store.add_message(
            "loot",
            f"You take: {names}.",
            {"items": [a["id"] for a in added]},
            play["turn"],
        )
    return added


LOOT_GOLD = {"minion": "1d6", "standard": "2d6", "elite": "4d6+10", "boss": "10d10+20"}


def _renown_buff(store: WorldStore, character: dict[str, Any], buff: str) -> float:
    """A renown favour the hero holds in the region the party stands in (``play.renown``)."""
    region = ren.region_here(store)
    return ren.factor(character, region["id"] if region else None, buff)


def _cape_slot(item: dict[str, Any]) -> dict[str, Any]:
    """Artifacts of Power: about one epic-or-better cape in a thousand lets its wearer
    carry a second artifact."""
    if item.get("kind") == "cape" and cat.rarity_rank(item) >= 3 and random.random() < 1 / arts.CAPE_SLOT_ODDS:
        item["artifact_slot"] = True
        item["description"] = (item.get("description") or "") + " Its clasp could bear a second artifact."
    return item


def _artifact_spoils(store: WorldStore, play: dict[str, Any], character: dict[str, Any], fight: Any) -> None:
    """Artifacts of Power: worn artifacts grow, a boss leaves essence, and a world boss
    may give up its artifact (app/play/artifacts.py)."""
    rng = random.Random()
    for h in (character, *_fellows(store, character)):
        lines = arts.gain(h, int(fight.xp_total))
        for line in lines:
            store.add_message("loot", line, {"artifact": True}, play["turn"])
        if lines and h is not character:
            _save_character(store, h)
    lair = _boss_of(fight)
    if not lair:
        return
    itm.add_item(character, arts.essence(lair, rng.randint(2, 4) if lair["world"] else rng.randint(1, 2)))
    if lair["world"]:
        found = arts.on_kill(store, lair, rng)
        if found:
            itm.add_item(character, found)
            store.add_message(
                "loot",
                f"{lair['name']} gives up its artifact: {found['name']}! Only one exists in the world.",
                {"artifact": found["id"], "hero": character["id"]},
                play["turn"],
            )


def ordinary_loot(
    dice: Dice, fight: Any, level: int = 1, hero_id: str = "", chance: float = 1.0
) -> list[dict[str, Any]]:
    """What one hero finds on the fallen (personal loot, see ``play.loot``): gear and scrolls
    by the drop tables, plus pocket finds. Items, ready to add. A grind spot's fight drops
    gear of the spot's level, and its region's hardest spot now and then a unique."""
    rng = getattr(dice, "rng", None) or random.Random()
    foes = loot_.fallen(fight)
    spot = _grind_of(fight)
    held = (getattr(fight, "battle", None) or {}).get("continent_level") if isinstance(getattr(fight, "battle", None), dict) else None
    if held:
        level = int(held)  # drops of the land's levels, not the party's
    if spot:
        level = int(spot["level"])
    if _boss_of(fight):
        level = int(_boss_of(fight)["level"])
    found = loot_.roll_drops(rng, foes, level, hero_id, chance=chance) + loot_.pouch_finds(rng, foes)
    if spot and spot.get("hardest") and rng.random() < grd.UNIQUE_CHANCE:
        found.append(loot_.bind(loot_.unique_drop(rng, level), hero_id))
    boss = _boss_of(fight)
    if boss and getattr(fight, "status", "") == "victory":
        floor = bosses.WORLD_FLOOR if boss["world"] else bosses.REGION_FLOOR
        unique = bosses.WORLD_UNIQUE if boss["world"] else 0.0
        found.insert(0, loot_.trophy(rng, int(boss["level"]), hero_id, floor, boss, unique))
    return found


def _boss_of(fight: Any) -> dict[str, Any] | None:
    """The great foe a card fight is against (a lair), as the fight recorded it, or None."""
    battle = getattr(fight, "battle", None)
    return (battle or {}).get("world_boss") if isinstance(battle, dict) else None


def _grind_of(fight: Any) -> dict[str, Any] | None:
    """The grind spot a card fight is at, as the fight recorded it, or None."""
    battle = getattr(fight, "battle", None)
    return (battle or {}).get("grind") if isinstance(battle, dict) else None


def _take_loot(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: Any,
    dice: Dice,
) -> list[dict[str, Any]]:
    """Each hero's own drops go straight into their pack."""
    arts_on = addon_on(store, "artifacts_of_power")
    taken = [
        itm.add_item(character, _cape_slot(item) if arts_on else item)
        for item in ordinary_loot(
            dice, fight, int(character.get("level", 1)), character["id"], chance=1 + _renown_buff(store, character, "spoils")
        )
    ]
    if taken:
        names = ", ".join(
            i["name"] + (f" ({i['rarity']})" if i.get("rarity", "common") != "common" else "") for i in taken
        )
        store.add_message(
            "loot",
            f"{character['name']} takes {names}.",
            {"items": [i["id"] for i in taken], "hero": character["id"]},
            play["turn"],
        )
    rng = getattr(dice, "rng", None) or random.Random()
    _pet_after_fight(store, play, character, fight, rng)
    horn = mnt.roll_horn(rng, _grind_of(fight))
    if horn:
        itm.add_item(character, horn)
        store.add_message("loot", f"{character['name']} finds {horn['name']}!", {"hero": character["id"], "horn": True}, play["turn"])
    finds = rel.roll_finds(rng, character, loot_.fallen(fight), _grind_of(fight), bool(_boss_of(fight)))
    if finds:
        store.add_message(
            "loot",
            f"{character['name']} finds " + "; ".join(rel.describe(store, finds, character)) + ".",
            {"relics": finds, "hero": character["id"]},
            play["turn"],
        )
    return taken


def _pet_after_fight(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], fight: Any, rng: random.Random
) -> None:
    """After a won fight: the active pet's share of the XP, what it fetched, and now and then
    a young creature left behind among the fallen."""
    lines = []
    mine = pet_.active(character)
    if mine:
        if pet_.gain(mine, round(int(getattr(fight, "xp_total", 0)) * pet_.XP_SHARE)):
            lines.append(f"{mine['name']} grows stronger (pet level {mine['level']}).")
        found = pet_.find(rng, mine, int(character.get("level", 1)))
        if found:
            itm.add_item(character, found)
            lines.append(f"{mine['name']} brings back {found['name']}.")
    young = pet_.roll_drop(rng, loot_.fallen(fight), pet_.animals_here(store, _party_hex(store)))
    if young:
        try:
            pet_.adopt(character, young)
            lines.append(f"A young {young['species']} follows {character['name']} from the fight: a new pet.")
        except ValueError:
            pass
    if lines:
        store.add_message("loot", " ".join(lines), {"pet": True, "hero": character["id"]}, play["turn"])


LOOT_WINDOW_S = 60  # how long the party has to say need or pass


def claim_loot(store: WorldStore, hero_id: str, loot_id: str, choice: str) -> None:
    play = get_play(store) or {}
    entry = next((e for e in play.get("loot", []) if e["id"] == loot_id), None)
    if not entry:
        raise PlayError("That's already been shared out")
    if hero_id not in pty.players(store, ADVENTURE.get()):
        raise PlayError("Only the party can claim it")
    entry["claims"][hero_id] = "need" if choice == "need" else "pass"
    store.set_meta("play", play)


def settle_loot(store: WorldStore, present: set[str], dice: Dice | None = None, now: float | None = None) -> bool:
    """Hand out spoils everyone here has answered for (or whose time is up). Needers roll a
    d100 and the highest takes it; if nobody needs it, the party leader carries it to sell.
    ``present``: the heroes whose players are here. Returns True if anything was settled."""
    import time as _time

    play = get_play(store) or {}
    if not play.get("loot"):
        return False
    now = now or _time.time()
    dice = dice or Dice()
    heroes = pty.players(store, ADVENTURE.get())
    waiting = [h for h in heroes if h in present] or heroes
    kept, done = [], False
    for entry in play["loot"]:
        if now < entry["deadline"] and any(h not in entry["claims"] for h in waiting):
            kept.append(entry)
            continue
        needers = [h for h in heroes if entry["claims"].get(h) == "need"]
        rolls = {h: dice.roll("1d100").total for h in needers}
        winner = max(needers, key=lambda h: rolls[h]) if needers else heroes[0]
        sheet = store.get_character(winner)
        if sheet:
            itm.add_item(sheet, entry["item"])
            _save_character(store, sheet)
            names = {h: (store.get_character(h) or {}).get("name", "?") for h in needers}
            how = (
                " (" + ", ".join(f"{names[h]} rolled {rolls[h]}" for h in needers) + ")"
                if len(needers) > 1
                else " (the only one who needed it)" if needers else " (nobody needed it)"
            )
            store.add_message("loot", f"{sheet['name']} takes {entry['item']['name']}{how}.", {"items": [entry["item"]["id"]], "hero": winner}, play["turn"])
        done = True
    play["loot"] = kept
    if done:
        store.set_meta("play", play)
    return done


def _log_combat(
    store: WorldStore, play: dict[str, Any], fight: cfight.CardFight, start_at: int
) -> None:
    for entry in fight.log[start_at:]:
        text = cfight.describe(entry)
        if text:
            store.add_message("combat", text, {**entry, "cards": True}, play["turn"])


def _sync_hp(store: WorldStore, character: dict[str, Any], fight: cfight.CardFight) -> None:
    """Copy hit points, resources and belt items used from the fight back to every sheet
    (``character`` is updated in place and saved by the caller; the others are saved here)."""
    _sync_cards(store, character, fight)


def _sync_cards(store: WorldStore, character: dict[str, Any], fight: cfight.CardFight) -> None:
    """HP (back to the sheet's own scale), spent slots and pool points, and belt items used."""
    for f in fight.battle["fighters"]:
        if f["side"] != "party" or not f.get("character_id") or f.get("ship"):
            continue  # (a ship's hull is settled by naval.sync_hulls)
        mine = f["character_id"] == character["id"]
        sheet = character if mine else store.get_character(f["character_id"])
        if not sheet:
            continue
        sheet["hp"] = max(0, round(f["hp"] / cdecks.card_factor(sheet)))
        stays = cst.lingering(f.get("statuses") or {}, fight.battle.get("status_defs"))
        if stays:
            sheet.setdefault("lingering", {}).update(stays)
        if f.get("resources"):
            sheet["resources"] = f["resources"]
        for item_id in f.pop("belt_used", []) or []:
            if any(i["id"] == item_id for i in sheet.get("inventory", [])):
                itm.remove_item(sheet, item_id, 1)
        if fight.battle["status"] != "active" and not f.get("grown"):
            f["grown"] = True  # a gimmick's Bond or forge grows once a fight
            g = cgm.of_fighter(f)
            lines = g.after_fight(sheet, f, fight.battle) if g else []
            if lines:
                play = get_play(store)
                store.add_message("combat", f"{sheet['name']}: " + " ".join(lines), {"gimmick": g.id}, (play or {}).get("turn", 0))
        if not mine:
            _save_character(store, sheet)


def _reputation(
    store: WorldStore, play: dict[str, Any], changes: list[Any], character: dict[str, Any] | None = None
) -> None:
    """Record how the scene changed people's view of the player, and note it in the log. Each
    warmer view is a good deed: a little renown in the region (``play.renown``)."""
    if not changes:
        return
    good = 0
    day = int((store.get_meta("clock") or {}).get("day", 1))
    for moved in rep_.apply_changes(store, changes, day):
        if not moved["change"]:
            continue
        store.set_lore_discovered(moved["id"])
        warmer = moved["change"] > 0
        verb = "thinks better of you" if warmer else "thinks less of you"
        if moved["kind"] != "npc":
            verb = "warms to you" if warmer else "turns against you"
        text = f"{moved['name']} {verb} ({moved['change']:+d}): {moved['reason']}."
        store.add_message("reputation", text, moved, play["turn"])
        store.log_event("reputation", moved)
        good += warmer
    if good and character is not None and ren.award(store, character, ren.GOOD_WORD * good, "good word spreads", play["turn"]):
        _save_character(store, character)


def _react(store: WorldStore, play: dict[str, Any], reactions: Any) -> None:
    """Companions speak and their approval moves; they may warn the player, leave, or fall out
    with each other."""
    party = _party(store, play)
    if not reactions or not party:
        return
    matcher = NameMatcher({c["name"]: c["id"] for c in party})
    paired: dict[str, Any] = {}
    for r in reactions:
        cid = matcher.match(r.who)
        if cid and cid not in paired:
            paired[cid] = r
    for r in reactions:  # a reaction under the wrong name goes to whoever hasn't spoken
        if r not in paired.values():
            free = next((c["id"] for c in party if c["id"] not in paired), None)
            if free:
                paired[free] = r
    gone: set[str] = set()
    for c in party:
        reaction = paired.get(c["id"])
        if reaction is None:
            continue
        if reaction.says.strip():
            store.add_message(
                "companion",
                reaction.says.strip(),
                {"name": c["name"], "id": c["id"]},
                play["turn"],
            )
        change = comp.apply_reaction(c, reaction)
        if change["delta"]:
            store.log_event(
                "approval",
                {"companion": c["id"], "delta": change["delta"], "approval": c["companion"]["approval"]},
            )
        if change["leave"]:
            gone.add(c["id"])
            store.add_message(
                "companion_left",
                f"{c['name']} has had enough and leaves the party.",
                {"id": c["id"]},
                play["turn"],
            )
        elif change["warn"]:
            store.add_message(
                "companion_warn",
                f"{c['name']} is unhappy with how things are going. Keep crossing them and they'll leave.",
                {"id": c["id"]},
                play["turn"],
            )
        other = next((o for o in party if o["id"] != c["id"]), None)
        if other and reaction.toward_other and other["id"] not in gone and c["id"] not in gone:
            fell = comp.apply_bond(c, other, reaction.toward_other)
            if fell["split"]:
                # The one who likes the player less is the one who goes.
                leaver = min((c, other), key=lambda x: x["companion"]["approval"])
                leaver["companion"]["status"] = "left"
                gone.add(leaver["id"])
                store.add_message(
                    "companion_left",
                    f"{leaver['name']} won't travel another day beside "
                    f"{(other if leaver is c else c)['name']}, and leaves the party.",
                    {"id": leaver["id"]},
                    play["turn"],
                )
            elif fell["clash"]:
                store.add_message(
                    "companion_warn",
                    f"{c['name']} and {other['name']} are at each other's throats. {c['name']} wants you to choose: "
                    f"part ways with {other['name']}, or expect one of them to walk.",
                    {"id": c["id"], "other": other["id"]},
                    play["turn"],
                )
    for c in party:
        if c["id"] in gone:
            c["companion"]["status"] = "left"
            qst.drop_personal(store, c["id"], play["turn"])
        _save_character(store, c)
    if gone:
        play["companions"] = [x for x in play.get("companions", []) if x not in gone]


async def _end_combat(
    llm: LLMService,
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: cfight.CardFight,
    dice: Dice | None = None,
) -> None:
    """Settle the fight's results in code, then let the DM narrate the aftermath."""
    if (getattr(fight, "battle", None) or {}).get("naval"):
        await _end_naval(store, play, character, fight, dice)
        return
    foes = ", ".join(c.name for c in fight.combatants if c.side == "enemy")
    if fight.status == "victory":
        xp = fight.xp_total
        valor = round(xp * _renown_buff(store, character, "valor"))
        character["xp"] = int(character.get("xp", 0)) + rel.boosted(character, "xp", xp + valor)
        character["hp"] = max(1, character["hp"])  # carried through by a companion
        for ally in _party(store, play):
            ally["xp"] = int(ally.get("xp", 0)) + xp
            ally["hp"] = max(1, ally["hp"])
            _companion_levels(store, play, ally)
            _save_character(store, ally)
        for fellow in _fellows(store, character):  # every hero in the party earns it
            fellow["xp"] = int(fellow.get("xp", 0)) + rel.boosted(fellow, "xp", xp)
            fellow["hp"] = max(1, fellow["hp"])
            _save_character(store, fellow)
        dice = dice or Dice()
        gold = round(sum(
            dice.roll(LOOT_GOLD[c.threat]).total
            for c in fight.combatants
            if c.side == "enemy" and c.threat
        ) * rulebook.num("economy.gold"))
        heroes = [character, *_fellows(store, character)]
        if len(heroes) > 1:
            # A party splits the purse evenly and decides the spoils by need or pass.
            share, extra = divmod(gold, len(heroes))
            for n, h in enumerate(heroes):
                h["gold"] = int(h.get("gold", 0)) + rel.boosted(h, "gold", share + (extra if n == 0 else 0))
                if n:
                    _save_character(store, h)
            # Personal loot: each hero finds their own drops.
            taken = []
            for h in heroes:
                got = _take_loot(store, play, h, fight, dice)
                if h is not character and got:
                    _save_character(store, h)
                taken += got
            found = f"{gold} gold ({share} each)" + "".join(f", {i['name']}" for i in taken)
            result = f"Victory. Everyone gains {xp} XP. You find {found}."
        else:
            character["gold"] = int(character.get("gold", 0)) + rel.boosted(character, "gold", gold)
            taken = _take_loot(store, play, character, fight, dice)
            found = f"{gold} gold" + "".join(f", {i['name']}" for i in taken)
            result = f"Victory. You gain {xp} XP and find {found}."
        gone = [c for c in fight.combatants if c.side == "enemy" and c.out]
        yielded = [c.name for c in gone if c.out == "surrendered"]
        play["captives"] = {"names": yielded, "turn": play["turn"]} if yielded else None
        ran = [c.name for c in gone if c.out == "fled"]
        ready = lvl.status(character)
        if ready["pending"]:
            result += f" You have enough experience to reach level {ready['level'] + 1}: level up when you're ready."
        task = (
            f"The player won the fight against {foes}. They have {character['hp']}/{character['max_hp']} HP left "
            f"and took {found} from the fallen (already settled by the game). In one short paragraph, describe "
            "the scene after the fight and one telling detail: a clue, a consequence, or something about who these "
            "foes were."
            + (
                f" {', '.join(yielded)} surrendered and kneel before the player, waiting to see what happens to them; "
                "end there so the player can decide (question them, let them go, or worse)."
                if yielded
                else ""
            )
            + (f" {', '.join(ran)} fled and may spread word or return." if ran else "")
        )
    elif fight.status == "defeat" and play.get("permadeath"):
        character["hp"] = 0
        character["dead"] = True
        play["over"] = True
        result = f"Defeat. {character['name']} falls, and does not rise again."
        task = (
            f"The player character {character['name']} was killed by {foes}. This is the end of their story. "
            "Write a short, dignified epilogue: how they fell, and what the world remembers of them."
        )
    elif fight.status == "defeat":
        lost = int(character.get("gold", 0)) // 2
        character["gold"] = int(character.get("gold", 0)) - lost
        character["hp"] = 1
        for ally in _party(store, play):
            ally["hp"] = 1
            _save_character(store, ally)
        for fellow in _fellows(store, character):  # each player loses half their own purse
            fellow["gold"] = int(fellow.get("gold", 0)) - int(fellow.get("gold", 0)) // 2
            fellow["hp"] = 1
            _save_character(store, fellow)
        result = f"Defeat. You are left for dead with 1 HP{f' and robbed of {lost} gold' if lost else ''}."
        task = (
            f"The player was beaten by {foes} and left for dead, robbed of {lost} gold. Narrate them coming to "
            "later, hurt but alive, and what they find around them."
        )
    else:
        for ally in (*_party(store, play), *_fellows(store, character)):
            ally["hp"] = max(1, ally["hp"])
            _save_character(store, ally)
        result = "You escape."
        task = f"The player fled from the fight with {foes} and got away. Narrate the escape and where they end up nearby."
    store.add_message(
        "combat", result, {"event": "end", "status": fight.status}, play["turn"]
    )
    spot = _grind_of(fight)
    if spot:
        _grind_result(store, play, spot, fight.status)
    mythic = (getattr(fight, "battle", None) or {}).get("mythic_mount")
    if mythic and fight.status == "victory":
        beast = mnt.make("unique", random.Random(), name=mythic["name"], mythic=True, description=mythic["description"])
        line = mnt.take_in(store, character, beast, _party_hex(store))
        won = dict(store.get_world_meta("mythic_won") or {})
        won.setdefault(mythic["id"], []).append(character["id"])
        store.set_world_meta("mythic_won", won)
        store.add_message("loot", f"{mythic['name']} bows its head to {character['name']}. {line}", {"mythic": mythic["id"]}, play["turn"])
    boarded = (getattr(fight, "battle", None) or {}).get("boarding")
    if boarded and fight.status == "victory":
        prize = naval.PRIZE_GOLD * int(character.get("level", 1))
        character["gold"] = int(character.get("gold", 0)) + prize
        line = f"{boarded['name']} is yours to strip: {prize} gold in her hold."
        if boarded.get("ship") in ships_.TYPES and random.random() < naval.CAPTURE_ODDS:
            prize_ship = ships_.make(boarded["ship"], f"The captured {boarded['name']}", _party_hex(store))
            prize_ship["hull"] = max(1, prize_ship["max_hull"] // 3)
            ships_.owned(character).append(prize_ship)
            line += f" And she still floats: you take her as a prize ({ships_.TYPES[boarded['ship']]['label']})."
        store.add_message("loot", line, {"boarding": boarded["name"]}, play["turn"])
    guarded = (getattr(fight, "battle", None) or {}).get("relic_guardian")
    if guarded and fight.status == "victory":
        ren.award(store, character, ren.GUARDIAN, "freed a relic from its guardian", play["turn"])
        q = next((q for q in qst.active(store) if q.get("relic") == guarded), None)
        if q:
            qst.finish(store, q["id"], character, _party(store, play), play["turn"])
    if fight.status == "victory" and addon_on(store, "artifacts_of_power"):
        _artifact_spoils(store, play, character, fight)
    lair = _boss_of(fight)
    if lair and fight.status == "victory":
        bosses.slain(store, lair["id"])
        ren.award(store, character, ren.WORLD_BOSS if lair["world"] else ren.LAIR, f"felled {lair['name']}", play["turn"])
        crw.offer(character, "world_boss" if lair["world"] else "region_boss")
        store.add_message("loot", f"Three cards are yours to choose from for felling {lair['name']}: see your deck screen.",
                          {"reward": "cards"}, play["turn"])  # fmt: skip
        back = (bosses.WORLD_RESPAWN if lair["world"] else bosses.REGION_RESPAWN) // 3600
        store.add_message(
            "combat",
            f"{lair['name']} falls. Its lair stands empty, for now: in about {back} hours something new will claim it.",
            {"boss": lair["id"], "slain": True},
            play["turn"],
        )
    # Decided before the quest log moves on, so a fight that finished a quest gets the DM.
    # A grind spot's fights never call the DM; nor do a lair's.
    stock = bool(spot) or bool(lair) or bool(guarded) or bool(mythic) or bool(boarded) or not nar.aftermath_needs_dm(
        fight, bool(play.get("permadeath")), qst.active(store), _party_hex(store)
    )
    if fight.status == "victory":
        _track_quests(store, play, character, "victory", hex_=_party_hex(store))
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
    play["suggestions"] = []
    # The results above stand on their own; the DM only adds colour, and only when the fight
    # mattered. An ordinary scrap ends with a stock line and no model call.
    if stock:
        store.add_message("dm", nar.aftermath_line(random.Random(), fight), {"stock": True}, play["turn"])
        play["suggestions"] = suggest(store, character, [])
        return
    try:
        outcome = await dm_aftermath(
            llm, store, character, _party_hex(store), task, _party(store, play)
        )
    except LLMError:
        log.warning("The DM couldn't narrate the aftermath", exc_info=True)
        return
    store.add_message("dm", outcome.narration, {}, play["turn"])
    discover(store, [], outcome.narration, play["turn"])
    _react(store, play, getattr(outcome, "companions", None))
    _reputation(store, play, outcome.reputation, character)
    _quest_progress(store, play, character, outcome.quest_updates)


async def _finish(
    llm: LLMService, store: WorldStore, play: dict[str, Any], character: dict[str, Any]
) -> dict[str, Any]:
    _save_character(store, character)
    store.set_meta("play", play)
    journal_later(llm, store)
    return view(store)


# Journal notes being written right now, one per adventure, so a quick second turn doesn't
# start another over the same events.
_journaling: dict[tuple[str, str], asyncio.Task] = {}


def journal_later(llm: LLMService, store: WorldStore) -> asyncio.Task | None:
    """Bring the campaign journal up to date after the turn is answered, not before.

    The player reads and types while it's written; their next turn just starts from the
    notes as they stand. A failure is logged and tried again after a later turn.
    """
    key = (str(store.path), ADVENTURE.get())
    running = _journaling.get(key)
    if running and not running.done():
        return None

    async def run() -> None:
        try:
            await maybe_summarize(llm, store)
        except Exception:  # noqa: BLE001 - a failed note must never touch the game
            log.warning("Couldn't update the story summary", exc_info=True)
        finally:
            _journaling.pop(key, None)

    try:
        task = asyncio.get_running_loop().create_task(run())  # copies the adventure context
    except RuntimeError:  # no event loop (a plain function call in a script)
        return None
    _journaling[key] = task
    return task


async def journal_settled() -> None:
    """Wait for journal notes still being written (for tests and scripts)."""
    while _journaling:
        await asyncio.gather(*list(_journaling.values()), return_exceptions=True)


# ---- player actions --------------------------------------------------------------


async def _ensure_powers(
    llm: LLMService, store: WorldStore, play: dict[str, Any], character: dict[str, Any]
) -> None:
    """Heroes and companions from games begun before spells existed get theirs now."""
    if "powers" not in character:
        character.update(_combat_sheet(store, character))
        await pw.setup_powers(llm, store, character)
        _save_character(store, character)
    for ally in _party(store, play):
        if "powers" not in ally:
            await pw.setup_powers(llm, store, ally)
            _save_character(store, ally)
    for sheet in (character, *_party(store, play)):
        if pw.upgrade_pool(store, sheet):  # saves from before technique pools
            _save_character(store, sheet)


async def act(
    llm: LLMService,
    dice: Dice,
    store: WorldStore,
    text: str,
    power_note: str = "",
    group: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One DM turn. With ``group`` (several players' actions gathered in one window, each
    {hero, name, text}), the DM answers them all in one scene."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError(fight_busy(play))
    await _ensure_powers(llm, store, play, character)
    await ppl.ensure(llm, store, (character.get("location") or {}).get("settlement_id"))
    text = text.strip()
    if group and len(group) > 1:
        said = "\n".join(f'- {g["name"]}: "{g["text"].strip()}"' for g in group)
        task = (
            f"The players act together this turn:\n{said}\n"
            + power_note
            + "Respond as the DM to all of them in one scene. If an outcome is uncertain, fill check for the "
            "most important attempt (name who makes it in check.roller) and stop before its result."
        )
    else:
        group = [{"hero": character["id"], "name": character["name"], "text": text}]
        task = (
            f'The player says: "{text}"\n'
            + power_note
            + "Respond as the DM. If the outcome is uncertain, fill check and stop before the result."
        )
    if play.get("pending_check"):
        task += f" (They chose not to attempt: {play['pending_check']['reason']}.)"
    turn = await dm_turn(
        llm, store, character, _party_hex(store), task, _party(store, play)
    )
    play["turn"] += 1
    for g in group:
        store.add_message("player", g["text"].strip(), {"hero": g["hero"], "name": g["name"]}, play["turn"])
    fight = _apply_turn(
        store, play, character, turn, dice, allow_check=True, allow_combat=True
    )
    if not fight:  # naming someone in their town counts as speaking with them
        here = (character.get("location") or {}).get("settlement_id")
        _track_quests(store, play, character, "speak", text=" ".join(g["text"] for g in group), here=here)
    if not fight and not play.get("pending_check"):
        fight = _guards(store, play, character, dice)
    if fight and fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    return await _finish(llm, store, play, character)


async def roll_check(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    play, character = _require(store)
    check = play.get("pending_check")
    if not check:
        raise PlayError("There's no check to roll")
    roller = store.get_character(check.get("hero") or "") or character
    mod = (
        check_modifier(roller, check["skill"]) + cst.check_bonus(roller) + rel.bonus(roller, "check")
        + pet_.check_bonus(roller, check["skill"])
    )
    roll = dice.d20(
        mod,
        advantage=check["mode"] == "advantage",
        disadvantage=check["mode"] == "disadvantage",
    )
    natural = roll.total - mod
    success = roll.total >= check["dc"]
    mode = f" with {check['mode']}" if check["mode"] != "normal" else ""
    verdict = "Success" if success else "Failure"
    whose = f"{roller['name']}'s " if roller["id"] != character["id"] or _fellows(store, character) else ""
    text = f"{whose}{check['label']} check{mode} (DC {check['dc']}) to {check['reason']}: {roll.detail}. {verdict}."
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
        f"{roller['name'] if whose else 'The player'} attempted to {check['reason']} and rolled {check['label']}: {roll.total} against DC {check['dc']}"
        f"{flavour}. The attempt is a {'SUCCESS' if success else 'FAILURE'}. Narrate exactly that outcome. "
        "Do not ask for another check now."
    )
    turn = await dm_turn(
        llm, store, character, _party_hex(store), task, _party(store, play)
    )
    fight = _apply_turn(
        store, play, character, turn, dice, allow_check=False, allow_combat=True
    )
    if fight and fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    return await _finish(llm, store, play, character)


async def combat_auto(llm: LLMService, dice: Dice, store: WorldStore, away: set[str] | None = None) -> dict[str, Any] | None:
    """Let the game play heroes whose players are away (``away``: their hero ids, played
    until they come back), or end the round for heroes who ran out of time (``away``
    None). Returns the new view, or None if there was nothing to do."""
    play = get_play(store)
    if not play or play.get("mode") != "combat" or not play.get("combat"):
        return None
    return await _cards_auto(llm, dice, store, play, away)


CARD_MOVES = ("play", "end", "flee", "surrender", "belt")


async def card_action(
    llm: LLMService,
    dice: Dice,
    store: WorldStore,
    move: str,
    uid: str | None = None,
    target_id: str | None = None,
    index: int | None = None,
) -> dict[str, Any]:
    """One move in a card fight: play a card, end the turn, run, demand surrender, or use
    something from the belt."""
    play, character = _require(store)
    if play["mode"] != "combat" or not cfight.is_cards(play.get("combat")):
        raise PlayError("You aren't in a card fight")
    fight = cfight.CardFight.from_dict(play["combat"])
    battle = fight.battle
    me = fight.hero_of(character["id"])
    if not me or not ceng.alive(me):
        raise PlayError("Your hero can't act in this fight")
    me["auto"] = False  # they're here: they play their own hand again
    rng = getattr(dice, "rng", None) or random.Random()
    before, round_before = len(battle["log"]), battle["round"]
    skills = character.get("skills") or {}
    try:
        if move == "play":
            ceng.play_card(battle, rng, me["id"], uid or "", target_id)
        elif move == "end":
            ceng.end_turn(battle, rng, me["id"])
        elif move == "flee":
            ceng.flee(battle, rng, me["id"], max(skills.get("Athletics", 0), skills.get("Acrobatics", 0)))
        elif move == "surrender":
            ceng.demand_surrender(battle, rng, me["id"], max(skills.get("Persuasion", 0), skills.get("Intimidation", 0)))
        elif move == "belt":
            ceng.use_belt(battle, me["id"], int(index or 0), target_id)
        else:
            raise PlayError("That isn't a move in a card fight")
    except ceng.CardError as exc:
        raise PlayError(str(exc)) from exc
    return await _after_cards(llm, dice, store, play, character, fight, before, round_before)


async def _after_cards(
    llm: LLMService,
    dice: Dice,
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: cfight.CardFight,
    before: int,
    round_before: int,
) -> dict[str, Any]:
    play["turn"] += 1
    _log_combat(store, play, fight, before)
    _sync_hp(store, character, fight)
    play["combat"] = fight.to_dict()
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    else:
        await _round_line(llm, store, play, character, fight, round_before)
    return await _finish(llm, store, play, character)


async def _cards_auto(
    llm: LLMService, dice: Dice, store: WorldStore, play: dict[str, Any], away: set[str] | None
) -> dict[str, Any] | None:
    """Heroes whose players are away are played by the game; once everyone still here is
    ready, the foes act. With ``away`` None the round timer ran out: the game finishes the
    turns of everyone still choosing."""
    fight = cfight.CardFight.from_dict(play["combat"])
    battle = fight.battle
    if battle["status"] != "active":
        return None
    rng = getattr(dice, "rng", None) or random.Random()
    if away is None:  # the round timer ran out
        before, round_before = len(battle["log"]), battle["round"]
        if not ceng.time_out(battle, rng):
            return None
        character = store.get_character(play["character_id"])
        if not character:
            return None
        return await _after_cards(llm, dice, store, play, character, fight, before, round_before)
    changed = False
    for h in ceng.player_heroes(battle):
        want = h.get("character_id") in away
        changed |= bool(h.get("auto")) != want
        h["auto"] = want
    before, round_before = len(battle["log"]), battle["round"]
    here = [h for h in ceng.player_heroes(battle) if not h.get("auto")]
    if changed and here and all(h["ready"] for h in here):
        ceng.finish_hero_phase(battle, rng)
    ceng.advance(battle, rng)
    if not changed and len(battle["log"]) == before:
        return None
    character = store.get_character(play["character_id"])
    if not character:
        return None
    return await _after_cards(llm, dice, store, play, character, fight, before, round_before)


async def _round_line(
    llm: LLMService,
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: cfight.CardFight,
    round_before: int,
) -> None:
    """With several players in a fight, the DM sums up each round in a sentence or two."""
    players = [c for c in fight.combatants if c.side == "party" and c.controlled == "player"]
    if fight.round <= round_before or len(players) < 2:
        return
    lines = [m["text"] for m in store.list_messages(limit=40) if m["kind"] == "combat"][-12:]
    task = (
        f"Round {round_before} of the fight just ended. What happened, as settled by the game:\n"
        + "\n".join(lines)
        + "\nIn one or two vivid sentences, describe the round as a whole. No numbers, and don't decide anything new."
    )
    try:
        line = await dm_round(llm, store, character, _party_hex(store), task)
    except LLMError:
        log.warning("The DM couldn't sum up the round", exc_info=True)
        return
    store.add_message("dm", line.narration, {"round": round_before}, play["turn"])


def combat_order(store: WorldStore, ally_id: str, order: str, focus_id: str | None) -> dict[str, Any]:
    """Tell a companion how to fight: their own judgment, focus a foe, or hold back."""
    play, _ = _require(store)
    if play["mode"] != "combat" or not play.get("combat"):
        raise PlayError("You aren't in a fight")
    try:
        ally = ceng.set_order(play["combat"], ally_id, order, focus_id)
    except ceng.CardError as exc:
        raise PlayError(str(exc)) from exc
    store.set_meta("play", play)
    store.log_event("order", {"ally": ally["id"], "order": order, "focus": focus_id})
    return view(store)


def route_preview(store: WorldStore, dest: list[int]) -> dict[str, Any]:
    _require(store)
    _, route = _plan(store, dest)
    return {**route.to_dict(), "destination": _place_name(store, dest)}


def _plan(store: WorldStore, dest: list[int]):
    here = _party_hex(store)
    if not here:
        raise PlayError("The party isn't on the map")
    revealed = {tuple(h) for h in store.get_meta("revealed") or []}
    sailing = bool((get_play(store) or {}).get("fleet"))
    if tuple(dest) not in revealed and not sailing:  # a ship may sail into unmapped waters
        raise PlayError("You can only travel to places you've seen on the map")
    fleet = ships_.fleet(_heroes(store)) if sailing else None
    terrain = Terrain(store.load_map(), store.get_meta("map_size"), rough=_agility(store), fleet=fleet)
    route = terrain.route(tuple(here), tuple(dest))
    if route is None:
        raise PlayError(
            ("There's no way to sail there" + ("" if (fleet or {}).get("ocean") else ": a rowboat can't cross open ocean")
             if sailing else "There's no way to get there on foot")
            if tuple(here) != tuple(dest)
            else "You're already there"
        )  # fmt: skip
    return terrain, route


def _heroes(store: WorldStore) -> list[dict[str, Any]]:
    """Every player's hero in this party (fresh from the store)."""
    return [h for h in (store.get_character(x) for x in pty.players(store, ADVENTURE.get())) if h]


def _agility(store: WorldStore) -> float:
    """A party crosses rough country as fast as its least nimble player's hero."""
    from app.skills import training as trn

    levels = [trn.level_of(h, "agility") for h in (store.get_character(x) for x in pty.players(store, ADVENTURE.get())) if h]
    return trn.agility_factor(min(levels) if levels else 1)


def _stop_training(store: WorldStore, reason: str, character: dict[str, Any]) -> None:
    """Everyone in the party stops what they were training (``character``, the acting hero,
    is the caller's copy and is saved by the caller)."""
    from app.skills import service
    from app.skills import training as trn

    if trn.active(character):
        service.save(store, character)
        service.settle(store, character["id"])
        fresh = store.get_character(character["id"]) or {}
        for key in ("training", "skill_xp", "inventory", "gold"):
            if key in fresh:
                character[key] = fresh[key]
        trn.stop(character, reason)
    others = [h for h in pty.players(store, ADVENTURE.get()) if h != character["id"]]
    service.stop_all(store, others, reason)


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
    seen = nar.visited(store, play, character)  # before the hero moves (older saves seed from here)
    _stop_training(store, "You set off.", character)
    play["grind"] = None  # leaving a grind spot ends the run there
    if (play.get("away") or {}).get("status") == "active":
        play["away"] = None  # nor will the party be grinding there while you're away
    regions = {e["id"]: e for e in store.list_entities("region")}
    unrest = wld.danger_bonus(store)  # bandits, sieges and wars make roads worse
    danger = {
        rid: max(1, min(5, int(e["data"].get("danger_level", 2)) + unrest.get(rid, 0)))
        for rid, e in regions.items()
    }
    rng = rng or random.Random()
    sailing = bool(play.get("fleet"))
    encounter = None if sailing else roll_encounter(rng, terrain, route, danger)
    sea_lines: list[str] = []
    if sailing:  # the sea's own trouble instead of the road's
        at_sea = ships_.sea_days(route.path, terrain.cells)
        sea = naval.roll(rng, at_sea, rep_.wanted_by(store)) or ships_.roll_sea(rng, at_sea)
        if sea and sea["kind"] == "beast":
            sea = naval.beast_event(rng, store, list(dest), sea["day"])
        if sea and sea.get("specs"):  # a fight at sea: ship against ship (or monster)
            at = max(1, min(len(route.path) - 2, round((len(route.path) - 1) * sea["day"] / max(1, route.days))))
            encounter = {"index": at, "day": sea["day"], "region_id": None, "danger": 2, "sea": sea}
        elif sea and sea["kind"] == "storm":
            fleet_sheets = [character, *_fellows(store, character)]
            hit = ships_.storm(fleet_sheets, sea["harm"])
            sea_lines.append(f"On day {sea['day']} a storm batters the fleet: {', '.join(hit)}.")
        elif sea and sea["kind"] == "flotsam":
            character["gold"] = int(character.get("gold", 0)) + int(sea["gold"])
            sea_lines.append(f"On day {sea['day']} you fish {sea['gold']} gold's worth of salvage from the water.")
    hunters = None
    wanted = rep_.wanted_by(store)
    if not encounter and not sailing and wanted and len(route.path) > 2 and rng.random() < rep_.BOUNTY_ODDS:
        # Someone put a price on the player's head, and the hunters catch up on the road.
        at = len(route.path) // 2
        hunters = {"by": wanted[0], "index": at}
        encounter = {
            "index": at,
            "day": max(1, round(route.days * at / (len(route.path) - 1))),
            "region_id": route.regions[0] if route.regions else None,
            "danger": 0,
        }
    stop = encounter["index"] if encounter else len(route.path) - 1
    shut = None
    if not encounter:
        town = next(
            (e for e in store.list_entities("settlement") if e["data"].get("hex") == list(dest)),
            None,
        )
        if town and len(route.path) > 1 and rep_.town_standing(store, town) <= rep_.GATES_SHUT_AT:
            shut = town  # they won't let the player in: stop at the last hex outside
            stop = len(route.path) - 2
    path = route.path[: stop + 1]
    days = encounter["day"] if encounter else route.days
    if not sailing:  # ships set their own pace (in the route's cost); mounts stay aboard
        pace = mnt.speed([character, *_fellows(store, character)])
        days = mnt.travel_days(days, pace)
    size = store.get_meta("map_size")
    store.set_meta(
        "revealed", reveal_route(size, path, store.get_meta("revealed") or [])
    )
    end = list(path[-1])
    store.set_meta("party", {"hex": end})
    from app.worldgen import continents as ct

    first_here = ct.touch(store, end)
    if first_here:
        store.add_message("travel", first_here, {"landed": True})
    if sailing:
        ships_.move([character], end)
        for fellow in _fellows(store, character):
            ships_.move([fellow], end)
            _save_character(store, fellow)
    # The world's clock runs in real time; one party's journey doesn't move it.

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
        where = region["name"] if region else ("the open sea" if sailing else "the wilds")
        summary = f"You set out from {origin} for {target}. On day {encounter['day']}, in {where}, trouble finds you."
        if hunters:
            summary = (
                f"You set out from {origin} for {target}. On day {encounter['day']}, bounty hunters sent by "
                f"{hunters['by']['name']} catch up with you."
            )
        task = (
            f"The party travelled from {origin} towards {target} through {through or 'the wilds'}. On day "
            f"{encounter['day']} of the journey, in {where} (danger {encounter['danger']}/5), they meet hostile "
            "creatures or people that fit this region. Describe the ambush or confrontation and start combat "
            "with fitting foes; a more dangerous region means tougher foes."
        )
    elif shut:
        summary = nar.shut_line(days, origin, shut["name"])
    elif here_name and nar.hex_key(end) not in seen:  # a first arrival: the DM writes the scene
        summary = f"You travel {days} {day_word} from {origin} to {target}" + (
            f" through {through}." if through else "."
        )
    else:  # a return trip, or a stop in open country: one line from the game
        summary = nar.journey_line(random.Random(), days, through, here_name)
    first_visit = not encounter and not shut and bool(here_name) and nar.hex_key(end) not in seen
    meals = _eat_on_the_road(store, play, character, days, end, dice)
    if sailing:
        summary = summary.replace("You travel", "You sail").replace("You set out", "You set sail")
    store.add_message(
        "travel",
        summary + "".join(f" {x}" for x in sea_lines) + (f" {meals}" if meals else ""),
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
    specs = []
    if hunters:
        by = hunters["by"]["name"]
        specs = [
            {"name": "Bounty hunter", "threat": "standard", "count": 2, "attack_name": "a crossbow",
             "ranged": True, "description": f"Hired by {by} to bring the player in."},
            {"name": "Hunt captain", "threat": "elite", "count": 1, "attack_name": "a weighted net",
             "ranged": False, "description": f"Leads the hunters {by} sent."},
        ]  # fmt: skip
        where = f"the road, hunted by agents of {by}"
    elif encounter and encounter.get("sea"):
        specs = naval.foe_specs(encounter["sea"])
        where = {"pirates": "the open sea, where pirates run them down",
                 "navy": f"the open sea, where warships of {encounter['sea'].get('by', 'a hostile power')} run them down",
                 }.get(encounter["sea"]["kind"], "the open sea, where something rises from the deep")  # fmt: skip
    elif encounter:
        region = regions.get(encounter["region_id"] or "")
        specs = plan_ambush(
            rng,
            (region or {}).get("data", {}).get("foes") or [],
            encounter["danger"],
        )
    if specs:
        # The world named its own foes: the code picks who attacks and how many, and the
        # DM only describes the ambush. (Worlds made before regional foes fall through.)
        if encounter and encounter.get("sea"):
            fight = _new_naval_fight(store, play, character, encounter["sea"], dice)
        else:
            fight = _new_fight(store, play, character, specs, dice)
        task = (
            f"The party travelled from {origin} towards {target} through {through or 'the wilds'}. On day "
            f"{encounter['day']}, in {where}, they are attacked by exactly these foes: {_foe_roster(fight)}. "
            "Describe the ambush in one or two short paragraphs, ending as the fight begins. Do not resolve "
            "any attacks or say who wins."
        )
        party = _party(store, play)
        if party:
            task += f" {', '.join(c['name'] for c in party)} travels with the player."
        try:
            scene = await dm_scene(llm, store, character, end, task)
            store.add_message("dm", scene.narration, {}, play["turn"])
            discover(store, [], scene.narration, play["turn"])
        except LLMError:
            log.warning("The DM couldn't describe the ambush", exc_info=True)
        play["pending_check"] = None
        _open_fight(store, play, character, fight)
        if fight.status != "active":
            await _end_combat(llm, store, play, character, fight, dice)
        return await _finish(llm, store, play, character)

    if encounter:  # a world from before regional foes: the DM picks the ambushers
        turn = await dm_turn(llm, store, character, end, task, _party(store, play))
        fight = _apply_turn(store, play, character, turn, dice, allow_check=False, allow_combat=True)
        if fight and fight.status != "active":
            await _end_combat(llm, store, play, character, fight, dice)
        return await _finish(llm, store, play, character)

    if settlement and not shut:  # a town first visited gets its people now
        await ppl.ensure(llm, store, settlement["id"])
    # No ambush. The game tells the road itself; the DM writes only a first arrival somewhere
    # with a name, in the short scene format. The player's next action gets the full DM.
    if first_visit:
        task = (
            f"The party travelled {days} {day_word} from {origin} through {through or 'the countryside'} and "
            f"arrives at {here_name} for the first time. In one or two short paragraphs, describe the arrival "
            "and what they see first: the place's look, sound and mood, and one person or detail worth a "
            "closer look. Don't describe the road, and don't decide anything for the player."
        )
        party = _party(store, play)
        if party:
            task += f" {', '.join(c['name'] for c in party)} travels with the player."
        try:
            scene = await dm_scene(llm, store, character, end, task)
            store.add_message("dm", scene.narration, {}, play["turn"])
            discover(store, [], scene.narration, play["turn"])
        except LLMError:
            log.warning("The DM couldn't describe the arrival", exc_info=True)
    if not shut:
        nar.mark_visited(play, end)
        _track_quests(store, play, character, "arrive", hex_=end)
    play["suggestions"] = suggest(store, character, [f"Look around {here_name}" if here_name else "Look around"])
    return await _finish(llm, store, play, character)


def _eat_on_the_road(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], days: int, end: list[int], dice: Dice
) -> str:
    """Each hero eats a ration a day and feeds their companions; whoever has none forages.
    Returns the line to add to the journey's."""
    if days <= 0:
        return ""
    cell = next((h for h in store.load_map()["hexes"] if [h["col"], h["row"]] == list(end)), {})
    terrain = cell.get("terrain", "plains")

    def forage(sheet: dict[str, Any], dc: int) -> bool:
        return dice.roll("1d20").total + check_modifier(sheet, "Survival") >= dc

    lines = food.feed(character, _party(store, play), days, terrain, forage)
    for ally in _party(store, play):
        _save_character(store, ally)
    for fellow in _fellows(store, character):
        lines += food.feed(fellow, [], days, terrain, forage)
        _save_character(store, fellow)
    return " ".join(lines)


# ---- spells and abilities outside a fight -------------------------------------------


async def use_power(
    llm: LLMService,
    dice: Dice,
    store: WorldStore,
    power_id: str,
    target_id: str | None = None,
    text: str = "",
) -> dict[str, Any]:
    """Use an ability while exploring. Heals and wards are settled by code on the spot;
    anything else is described to the DM, who narrates what it does."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("In a fight, use abilities from the fight panel")
    await _ensure_powers(llm, store, play, character)
    power = next((p for p in character.get("powers", []) if p["id"] == power_id), None)
    if not power:
        raise PlayError("You don't know that ability")
    if power["effect"] == "shield":
        raise PlayError("Wards fade between fights; save it for a fight")
    res = character.setdefault("resources", {})
    try:
        spent = abl.spend(power, res, in_fight=False)
    except ValueError as exc:
        raise PlayError(str(exc)) from exc
    paid = f" ({spent})" if spent else ""
    if power["effect"] == "heal":
        n = abl.numbers(power, character)
        party = [character, *_party(store, play)]
        targets = party if power.get("area") else [
            next((c for c in party if c["id"] == target_id), character)
        ]
        parts = []
        for t in targets:
            roll = dice.roll(n["dice"])
            healed = min(roll.total * hp_scale(t), t["max_hp"] - t["hp"])
            t["hp"] += healed
            parts.append(f"{t['name']} recovers {healed} HP ({roll.detail}{_times(t)})")
            if t is not character:
                _save_character(store, t)
        play["turn"] += 1
        store.add_message(
            "power",
            f"{character['name']} uses {power['name']}{paid}: " + "; ".join(parts) + ".",
            {"power": power["name"], "effect": power["effect"]},
            play["turn"],
        )
        _save_character(store, character)
        store.set_meta("play", play)
        return view(store)
    _save_character(store, character)
    said = text.strip() or f"I use {power['name']}."
    note = (
        f"(The player uses their ability {power['name']}{paid}: {power['description']} "
        + (
            f"Its numbers if it comes to that: {abl.summary(power, character, pw.ruleset_of(store, character))} "
            if power["effect"] != "utility"
            else ""
        )
        + "Narrate what it does here; its cost is already paid.)\n"
    )
    return await act(llm, dice, store, said, power_note=note)


# ---- leveling ------------------------------------------------------------------


def _class_of(store: WorldStore, character: dict[str, Any]) -> dict[str, Any]:
    return store.get_entity(character["class"]["id"]) or {
        "name": character["class"]["name"],
        "data": {},
    }


def _companion_levels(
    store: WorldStore, play: dict[str, Any], ally: dict[str, Any]
) -> None:
    """Companions level up on their own as soon as they have the XP, and at level 3 take a path."""
    for gained in lvl.auto_level(ally, _hero_class(store, ally)):
        feats = "".join(
            f" They learn {f['name']}." for f in gained["features"] + gained["powers"]
        )
        store.add_message(
            "level",
            f"{ally['name']} reaches level {gained['level']} (+{gained['hp_gain']} HP).{feats}",
            {"id": ally["id"], **gained},
            play["turn"],
        )
    chosen = sub_.companion_pick(store, ally, [store.get_character(play["character_id"]) or {}, *_party(store, play)])
    if chosen:
        _announce_path(store, play, ally, chosen)


def _announce_path(store: WorldStore, play: dict[str, Any], ally: dict[str, Any], chosen: dict[str, Any]) -> None:
    """A companion has taken up a subclass: give them its abilities so far and tell the story."""
    learned = abl.refresh_powers(ally, pw.progression_of(store, ally), pw.ruleset_of(store, ally))
    gains = "".join(f" They learn {x['name']}." for x in chosen["data"].get("features", []) + learned)
    store.add_message(
        "level",
        f"{ally['name']} takes up the path of the {chosen['name']}.{gains}",
        {"id": ally["id"], "subclass": ally["subclass"], "powers": [p["name"] for p in learned]},
        play["turn"],
    )
    store.log_event("subclass_chosen", {"id": ally["id"], "subclass": chosen["id"]})


async def _companion_paths(llm: LLMService, store: WorldStore, play: dict[str, Any]) -> None:
    """At a long rest, the DM writes a path for any companion who reached level 3 with none to take."""
    hero = store.get_character(play["character_id"]) or {}
    for ally in _party(store, play):
        if not sub_.due(ally):
            continue
        if not ally.get("subclass_pending"):  # companions from before subclasses, or a path appeared since
            chosen = sub_.companion_pick(store, ally, [hero, *_party(store, play)])
            if chosen:
                _announce_path(store, play, ally, chosen)
                _save_character(store, ally)
                continue
        made = await sub_.companion_path(llm, store, ally)
        if made:
            _announce_path(store, play, ally, made)
        _save_character(store, ally)


def _hero_class(store: WorldStore, character: dict[str, Any]) -> dict[str, Any]:
    """The hero's class with their subclass's abilities folded into its list, for leveling."""
    klass = _class_of(store, character)
    if not character.get("subclass"):
        return klass
    return {**klass, "data": {**klass.get("data", {}), "abilities": pw.progression_of(store, character)}}


def level_preview(store: WorldStore) -> dict[str, Any]:
    _, character = _require(store)
    st = lvl.status(character)
    return {
        "status": st,
        "next": lvl.preview(character, _hero_class(store, character))
        if st["pending"]
        else None,
    }


def level_up(
    store: WorldStore, choice: lvl.LevelUpChoice, dice: Dice | None = None
) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Finish the fight before you level up")
    try:
        gained = lvl.level_up(character, _hero_class(store, character), choice, dice)
    except lvl.LevelUpError as exc:
        raise PlayError(str(exc)) from exc
    play["turn"] += 1
    parts = [f"+{gained['hp_gain']} HP" + (f" (rolled {gained['rolled']})" if gained["rolled"] else "")]
    parts += [f"{a} +{n}" for a, n in gained["increases"].items()]
    feats = "".join(
        f" You gain {f['name']}." for f in gained["features"] + gained["powers"]
    )
    store.add_message(
        "level",
        f"{character['name']} reaches level {gained['level']}: {', '.join(parts)}.{feats}",
        gained,
        play["turn"],
    )
    _save_character(store, character)
    store.set_meta("play", play)
    store.log_event("level_up", {"id": character["id"], "level": gained["level"]})
    return view(store)


def _rest_powers(store: WorldStore, sheet: dict[str, Any]) -> None:
    if sheet.get("powers") is not None:
        abl.refresh_powers(
            sheet, pw.progression_of(store, sheet), pw.ruleset_of(store, sheet), rest=True
        )


SHORT_RESTS_PER_DAY = 2


def short_rests_left(store: WorldStore) -> int:
    """Short rests left today for this hero's party (the count is the adventure's own)."""
    play = get_play(store) or {}
    if play.get("short_rest_day") != clk.read(store)["day"]:
        return SHORT_RESTS_PER_DAY
    return max(0, SHORT_RESTS_PER_DAY - int(play.get("short_rests", 0)))


def deck_info(store: WorldStore) -> dict[str, Any]:
    """The playing hero's cards and what they may do with them here: choose, upgrade at camp,
    or visit a trainer."""
    from app.skills import jobs

    play, character = _require(store)
    day = clk.read(store)["day"]
    town = shop.settlement_here(store)
    camp = play.get("long_rest_day") == day
    level = int(character.get("level", 1))
    deck = cdecks.deck_view(character, wst.of(store))
    gallery.dress_cards(store, deck["cards"])
    return {
        **deck,
        "where": cbuild.places(town, bool(town and jobs.has_guild(town)), camp, play["mode"] == "combat"),
        "camp_upgrade_left": camp and not cbuild.camp_upgrade_used(character, day),
        "prices": {"upgrade": cbuild.upgrade_price(level), "remove": cbuild.remove_price(level)},
        "gold": int(character.get("gold", 0)),
        "rewards": crw.view(character),
    }


def card_library(store: WorldStore) -> dict[str, Any]:
    _, character = _require(store)
    return crw.library(character)


async def forge_card(store: WorldStore, llm: LLMService, prompt: str) -> dict[str, Any]:
    """Every 5 levels the hero may make a card of their own: a draft from the player's words.
    Ask again as often as you like; ``keep_forged`` keeps the last one."""
    from app.play.cards import forge

    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    if not crw.forges_owed(character):
        raise PlayError(f"You make a card of your own every {crw.FORGE_EVERY} levels")
    if len(prompt.strip()) < 3:
        raise PlayError("Say what kind of card you want")
    card = await forge.design(llm, character, prompt)
    decks_rec = cdecks.record(character)
    decks_rec["forge_draft"] = card
    _save_character(store, character)
    return {**card, "text": cat.card_text(card)}


def keep_forged(store: WorldStore) -> dict[str, Any]:
    play, character = _require(store)
    rec = cdecks.record(character)
    card = rec.pop("forge_draft", None)
    if not card or not crw.forges_owed(character):
        raise PlayError("Make a card first")
    got = crw.add_card(character, card, "your own design")
    rec["forged"] = int(rec.get("forged", 0)) + 1
    _save_character(store, character)
    store.add_message("power", f"You make {got['name']} your own." + (" Your deck is full, so it waits among your left-out cards." if got.get("waiting") else ""),
                      {"deck": "forge"}, play["turn"])  # fmt: skip
    return deck_info(store)


def deck_change(
    store: WorldStore, action: str, card_id: str | None = None, left_out: list[str] | None = None
) -> dict[str, Any]:
    """Change the playing hero's deck: ``choose`` (which cards stay out), ``camp`` (today's
    free upgrade), ``upgrade`` or ``remove`` (at a trainer, for gold)."""
    info = deck_info(store)
    where = info["where"]
    play, character = _require(store)
    if action == "salvage":  # a learned card you don't want: gold, anywhere but a fight
        if play["mode"] == "combat":
            raise PlayError("Not in the middle of a fight")
        try:
            note = loot_.salvage_card(character, card_id or "")
        except loot_.LootError as exc:
            raise PlayError(str(exc)) from exc
        _save_character(store, character)
        store.add_message("power", note, {"deck": action}, play["turn"])
        return deck_info(store)
    if action in ("pick", "pass", "swap"):  # card rewards: keep one of three (anywhere but a fight)
        if play["mode"] == "combat":
            raise PlayError("Not in the middle of a fight")
        try:
            if action == "swap":
                crw.swap(character, card_id or "", (left_out or [""])[0])
                note = "You swap a card into your deck."
            else:
                offer_id, _, idx = (card_id or "").partition(":")
                got = crw.take(character, offer_id, int(idx) if action == "pick" and idx.isdigit() else None)
                if got is None:
                    note = "You pass on the cards offered."
                elif got.get("waiting"):
                    note = f"You take {got['name']}. Your deck is full, so it waits among your left-out cards: swap it in on your deck screen."
                else:
                    note = f"You take {got['name']} into your deck."
        except crw.RewardError as exc:
            raise PlayError(str(exc)) from exc
        _save_character(store, character)
        store.add_message("power", note, {"deck": action}, play["turn"])
        return deck_info(store)
    if action in ("gimmick", "rider"):  # the hero's gimmick, and a Regalia rider when one is on offer
        if play["mode"] == "combat":
            raise PlayError("Not in the middle of a fight")
        choice = card_id or ""
        if action == "gimmick":
            if choice and choice != "none" and not cgm.get(choice):
                raise PlayError("No such gimmick")
            character["gimmick"] = choice or None
            g = cgm.get(cgm.of_sheet(character))
            note = f"Your deck now turns on {g.name}." if g else "Your deck goes back to plain cards."
        else:
            g = cgm.get(cgm.of_sheet(character))
            if not g or not hasattr(g, "choose"):
                raise PlayError("Your gimmick has no riders to choose")
            try:
                note = f"Your Regalia gains a rider. {g.choose(character, choice)}"
            except ValueError as exc:
                raise PlayError(str(exc)) from exc
        _save_character(store, character)
        store.add_message("power", note, {"deck": action}, play["turn"])
        return deck_info(store)
    if not where["edit"]:
        raise PlayError(where["why"])
    try:
        if action == "choose":
            cbuild.set_left_out(character, left_out or [])
            note = "You rework your deck."
        elif action == "camp":
            if not where["camp"]:
                raise PlayError("Camp upgrades come with a long rest")
            c = cbuild.camp_upgrade(character, card_id or "", clk.read(store)["day"])
            note = f"By the campfire you sharpen {c['name']}."
        elif action == "train":  # a trainer shows three cards; the hero keeps one
            if not where["trainer"]:
                raise PlayError("Trainers work at the craft guild of a town or city")
            price = crw.trainer_price(int(character.get("level", 1)))
            if int(character.get("gold", 0)) < price:
                raise PlayError(f"That costs {price} gold")
            character["gold"] = int(character.get("gold", 0)) - price
            crw.offer(character, "trainer")
            note = f"The trainer shows you three ways to fight ({price} gold). Pick one on your deck screen."
        elif action in ("upgrade", "remove"):
            if not where["trainer"]:
                raise PlayError("Trainers work at the craft guild of a town or city")
            price = info["prices"][action]
            if int(character.get("gold", 0)) < price:
                raise PlayError(f"That costs {price} gold")
            c = cbuild.upgrade(character, card_id or "") if action == "upgrade" else cbuild.remove(character, card_id or "")
            character["gold"] = int(character.get("gold", 0)) - price
            note = (
                f"The trainer drills you until {c['name']} comes naturally ({price} gold)."
                if action == "upgrade"
                else f"The trainer helps you unlearn {c['name']} ({price} gold)."
            )
        else:
            raise PlayError("Unknown deck change")
    except cbuild.DeckError as exc:
        raise PlayError(str(exc)) from exc
    _save_character(store, character)
    if action != "choose":
        store.add_message("power", note, {"deck": action}, play["turn"])
    store.log_event("deck", {"action": action, "card": card_id})
    return deck_info(store)


def long_rest_ready(store: WorldStore) -> bool:
    """One long rest per game day (a real hour) for each hero's party."""
    play = get_play(store) or {}
    return play.get("long_rest_day") != clk.read(store)["day"]


def short_rest(store: WorldStore, dice: Dice) -> dict[str, Any]:
    """An hour's breather: each of the party rolls a hit die (+CON) to heal and refills their
    technique pool. Spells wait for a long rest. Twice a day; no DM call."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("You can't rest during a fight")
    if not short_rests_left(store):
        raise PlayError("You've already taken two short rests today; a long rest will set you right")
    parts = _breather(store, play, character, dice)
    day = clk.read(store)["day"]
    used = int(play.get("short_rests", 0)) if play.get("short_rest_day") == day else 0
    play.update(short_rest_day=day, short_rests=used + 1)
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message(
        "rest",
        "You take a short rest. " + ("; ".join(parts) + "." if parts else "Nobody needed it."),
        {"short": True},
        play["turn"],
    )
    store.set_meta("play", play)
    store.log_event("short_rest", {"day": day})
    return view(store)


def _breather(store: WorldStore, play: dict[str, Any], character: dict[str, Any], dice: Dice) -> list[str]:
    """A short rest's healing for the whole party: a hit die (+CON) each, and their technique
    pool back. What each recovered, for the story line."""
    parts = []
    for sheet in (character, *_fellows(store, character), *_party(store, play)):
        pw.upgrade_pool(store, sheet)
        roll = dice.roll(f"1d{int(sheet.get('hit_die') or 8)}")
        con = int(((sheet.get("abilities") or {}).get("CON") or {}).get("mod", 0))
        healed = min(max(1, roll.total + con) * hp_scale(sheet), sheet["max_hp"] - sheet["hp"])
        sheet["hp"] += healed
        regained = abl.short_rest(sheet.setdefault("resources", {}))
        bits = [f"{healed} HP"] if healed else []
        shaken_off = [sheet["lingering"][k]["name"] for k in list(sheet.get("lingering") or {})
                      if sheet["lingering"][k].get("until") == "short"]  # fmt: skip
        cst.rest(sheet, long=False)
        if shaken_off:
            bits.append("shakes off " + ", ".join(shaken_off))
        if regained:
            bits.append(f"{regained} {abl.pool_name(sheet)}")
        if bits:
            parts.append(f"{sheet['name']} recovers {' and '.join(bits)}")
        _save_character(store, sheet)
    return parts


# ---- grind spots ---------------------------------------------------------------------
# Chained card fights at a spot (play.grind): no DM call anywhere. The streak counts fights
# won in a row at this spot; every fifth is the spot's boss, and beating it charges the well.


def _grind_state(play: dict[str, Any], spot_id: str, name: str = "") -> dict[str, Any]:
    """The run at this spot (a new one if the party was elsewhere): the story bar reads it."""
    g = play.get("grind") or {}
    if g.get("spot") != spot_id:
        g = {"spot": spot_id, "name": name, "streak": 0, "well": False, "won": 0}
    play["grind"] = g
    return g


def _grind_result(store: WorldStore, play: dict[str, Any], spot: dict[str, Any], status: str) -> None:
    g = _grind_state(play, spot["id"], spot.get("name", ""))
    if status == "victory":
        g["streak"] += 1
        g["won"] += 1
        if spot.get("boss_fight"):
            g["well"] = True
            store.add_message(
                "rest",
                f"With {spot['boss_name']} beaten, the well at {spot['name']} fills. Drink when you're ready.",
                {"grind": spot["id"], "well": True},
                play["turn"],
            )
    else:
        g["streak"] = 0  # the run is broken


def grind_view(store: WorldStore) -> dict[str, Any]:
    """The spot where the party stands (if any), its run so far, and the spots the party has
    seen, nearest first."""
    play, character = _require(store)
    here = _party_hex(store)
    spot = grd.spot_at(store, here)
    g = play.get("grind") or {}
    party = [character, *_fellows(store, character), *_party(store, play)]
    seen = grd.visible(store, store.get_meta("revealed") or [])
    if here:
        seen.sort(key=lambda s: abs(s["hex"][0] - here[0]) + abs(s["hex"][1] - here[1]))
    run = None
    if spot:
        streak = int(g.get("streak", 0)) if g.get("spot") == spot["id"] else 0
        run = {
            "streak": streak,
            "won": int(g.get("won", 0)) if g.get("spot") == spot["id"] else 0,
            "well": bool(g.get("well")) if g.get("spot") == spot["id"] else False,
            "next_boss": (streak + 1) % grd.BOSS_EVERY == 0,
            "to_boss": grd.BOSS_EVERY - streak % grd.BOSS_EVERY,
        }
    from app.play import away as away_

    return {
        "here": {**spot, "drops": grd.drops(spot)} if spot else None,
        "lair": lair_view(store),
        "run": run,
        "away": play.get("away"),
        "away_hours": away_.MAX_HOURS,
        "party_cp": grd.party_cp(party),
        "spots": seen,
        "boss_every": grd.BOSS_EVERY,
    }


async def grind_fight(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    """Take on the next fight at the spot the party stands on."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError(fight_busy(play))
    spot = grd.spot_at(store, _party_hex(store))
    if not spot:
        raise PlayError("There's no grind spot here")
    if not spot["foes"] and not spot.get("boss"):
        raise PlayError("Nothing comes to this spot (its region has no foes listed)")
    if int(character.get("hp", 0)) <= 0:
        raise PlayError("You're in no state to fight")
    g = _grind_state(play, spot["id"], spot["name"])
    number = int(g["streak"]) + 1
    rng = getattr(dice, "rng", None) or random.Random()
    specs = grd.fight_specs(spot, number, rng)
    boss = number % grd.BOSS_EVERY == 0 and bool(spot.get("boss"))
    level = grd.fight_level(spot, rng)
    fight = _new_card_fight(store, play, character, specs, dice, foe_level=level)
    fight.battle["grind"] = {
        "id": spot["id"],
        "name": spot["name"],
        "level": level,
        "hardest": spot["hardest"],
        "boss_fight": boss,
        "boss_name": spot["boss"]["name"] if spot.get("boss") else "",
    }
    play["turn"] += 1
    play["pending_check"] = None
    what = f"{spot['boss']['name']}, the spot's boss" if boss else "the next wave"
    store.add_message(
        "combat",
        f"{spot['name']}, fight {number} in a row: {what} comes at you.",
        {"grind": spot["id"], "number": number},
        play["turn"],
    )
    _open_fight(store, play, character, fight)
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    return await _finish(llm, store, play, character)


async def boss_fight(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    """Challenge the great foe whose lair the party stands in."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError(fight_busy(play))
    boss = bosses.at(store, _party_hex(store))
    if not boss:
        raise PlayError("There's no lair here")
    if not boss["alive"]:
        raise PlayError(f"The lair stands empty since {boss['name']} fell; something new will claim it soon")
    if int(character.get("hp", 0)) <= 0:
        raise PlayError("You're in no state to fight")
    fight = _new_card_fight(store, play, character, [bosses.spec(boss)], dice, foe_level=boss["level"])
    fight.battle["world_boss"] = {
        k: boss[k] for k in ("id", "name", "title", "level", "world", "attack_name")
    }
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message(
        "combat",
        f"You enter the lair of {boss['name']}, {boss['title']}.",
        {"boss": boss["id"]},
        play["turn"],
    )
    _open_fight(store, play, character, fight)
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    return await _finish(llm, store, play, character)


# ---- relics (app/play/relics.py) ------------------------------------------------------


def relics_view(store: WorldStore) -> dict[str, Any]:
    play, character = _require(store)
    out = rel.view(store, character)
    here = _party_hex(store)
    quests = {q.get("relic"): q for q in qst.all_quests(store) if q.get("relic") and q["status"] in ("active", "completed")}
    for r in out["quest"]:
        q = quests.get(r["id"])
        r["quest"] = q["status"] if q else None
        full = rel.quest_relic(store, r["id"]) or {}
        r["guardian_here"] = bool(
            q and q["status"] == "active" and full.get("hex") == here and all(s["done"] for s in q["objectives"][:-1])
        )
        r["guardian"] = full.get("guardian", "")
    play_v = nar.visited(store, play, character)
    out["towns"] = [
        {"id": t["id"], "name": t["name"]}
        for t in store.list_entities("settlement")
        if t["data"].get("hex") and nar.hex_key(t["data"]["hex"]) in play_v and t["data"].get("hex") != here
    ]
    out["mounts"] = [{"id": m["id"], "name": m["name"]} for m in mnt.owned(character) if not m.get("equipped")]
    mine = pty.adventure_of(store, character["id"])
    out["heroes"] = [
        {"id": c["id"], "name": c["name"]}
        for c in store.list_characters()
        if not c.get("companion") and not c.get("dead") and pty.adventure_of(store, c["id"]) != mine
    ]
    return out


def relic_seek(store: WorldStore, relic_id: str) -> dict[str, Any]:
    """Follow a quest relic's legend: a quest the game tracks."""
    play, character = _require(store)
    r = rel.quest_relic(store, relic_id)
    if not r:
        raise PlayError("No such relic")
    if rel.has_quest_relic(store, relic_id):
        raise PlayError("Someone has already claimed that relic")
    if any(q.get("relic") == relic_id and q["status"] == "active" for q in qst.all_quests(store)):
        raise PlayError("You're already following that legend")
    steps = []
    town = store.get_entity(r["town_id"] or "")
    if town:
        steps.append(qst.place_step(store, "go", f"Hear the legend in {town['name']}", town))
    poi = store.get_entity(r["poi_id"])
    steps.append(qst.place_step(store, "go", f"Find {r['place']}", poi))
    steps.append({"text": f"Defeat {r['guardian']}, who guards {r['name']}", "done": False, "kind": "guardian"})
    try:
        qst.start(
            store,
            title=f"The legend of {r['name']}",
            giver=town["name"] if town else r["region"],
            summary=r["legend"],
            steps=steps,
            size="large",
            level=max(int(character.get("level", 1)), int(r["level"])),
            turn=play["turn"],
            extra={"relic": relic_id},
        )
    except ValueError as e:
        raise PlayError(str(e)) from e
    store.set_meta("play", play)
    return view(store)


async def relic_guardian(llm: LLMService, dice: Dice, store: WorldStore, relic_id: str) -> dict[str, Any]:
    """Face the guardian of a quest relic, at its resting place, once the legend led you there."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError(fight_busy(play))
    r = rel.quest_relic(store, relic_id)
    q = next((q for q in qst.active(store) if q.get("relic") == relic_id), None)
    if not r or not q:
        raise PlayError("Follow the relic's legend first")
    if r["hex"] != _party_hex(store):
        raise PlayError(f"The relic rests at {r['place']}")
    if not all(s["done"] for s in q["objectives"][:-1]):
        raise PlayError("Follow the legend's steps first")
    spec = {
        "name": r["guardian"],
        "threat": "boss",
        "count": 1,
        "description": f"The guardian of {r['name']}.",
        "attack_name": r["guardian_attack"],
        "hp_mult": 2.0,
    }
    fight = _new_card_fight(store, play, character, [spec], dice, foe_level=r["level"])
    fight.battle["relic_guardian"] = relic_id
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message("combat", f"{r['guardian']} rises to guard {r['name']}.", {"relic": relic_id}, play["turn"])
    _open_fight(store, play, character, fight)
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    return await _finish(llm, store, play, character)


def relic_wear(store: WorldStore, relic_id: str, on: bool) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    try:
        rel.wear(character, relic_id, on)
    except ValueError as e:
        raise PlayError(str(e)) from e
    _save_character(store, character)
    return relics_view(store)


def relic_use(store: WorldStore, power: str, target: str = "") -> dict[str, Any]:
    """Use an uber relic's power."""
    play, character = _require(store)
    r = rel.of(character)
    if power not in r["uber"]:
        raise PlayError("You don't have that relic")
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    wait = rel.ready(character, power)
    if wait:
        raise PlayError(f"Its power returns in {max(1, round(wait / 60))} minutes")
    name = next(u["name"] for u in rel.world(store)["uber"] if u["id"] == power)
    if power == "endless_healing":
        heal = max(1, character["max_hp"] // 2)
        character["hp"] = min(character["max_hp"], character["hp"] + heal)
        line = f"You drink from {name} and heal {heal} HP."
    elif power == "endless_mana":
        _rest_powers(store, character)
        line = f"{name} fills you: your spell slots and class pools are full again."
    elif power == "town_teleport":
        town = store.get_entity(target)
        seen = nar.visited(store, play, character)
        if not town or town["kind"] != "settlement" or nar.hex_key(town["data"].get("hex") or [0, 0]) not in seen:
            raise PlayError("Pick a settlement you have visited")
        end = list(town["data"]["hex"])
        store.set_meta("party", {"hex": end})
        character["location"] = {"settlement_id": town["id"], "hex": end}
        play["grind"] = None
        _track_quests(store, play, character, "arrive", hex_=end)
        line = f"You hold up {name}, and step out in {town['name']}."
    elif power == "party_summon":
        line = _summon(store, character, target, name)
    elif power == "mount_swap":
        try:
            line = mnt.ride(store, character, target, owes=False, anywhere=True) + f" {name} called it to you."
        except ValueError as e:
            raise PlayError(str(e)) from e
    else:
        raise PlayError("Unknown power")
    r["used"][power] = time.time()
    play["turn"] += 1
    store.add_message("relic", line, {"relic": power}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return view(store)


def _summon(store: WorldStore, character: dict[str, Any], hero_id: str, name: str) -> str:
    from app.play import adventures as adv

    other = store.get_character(hero_id) if hero_id else None
    if not other or other.get("companion") or other["id"] == character["id"]:
        raise PlayError("Pick another player's hero in this world")
    adventure = pty.adventure_of(store, other["id"])
    if adventure == pty.adventure_of(store, character["id"]):
        raise PlayError(f"{other['name']} is already with you")
    here = _party_hex(store)
    with adv.playing(adventure):
        theirs = store.get_meta("play") or {}
        if theirs.get("mode") == "combat":
            raise PlayError(f"{other['name']} is in the middle of a fight")
        store.set_meta("party", {"hex": list(here)})
        theirs["grind"] = None
        store.set_meta("play", theirs)
    return f"You sound {name}, and {other['name']} is drawn to your side."


# ---- pets (app/play/pets.py) -----------------------------------------------------------


def pets_view(store: WorldStore) -> dict[str, Any]:
    _, character = _require(store)
    here = _party_hex(store)
    town = shop.settlement_here(store)
    owned = {p["species"] for p in (character.get("pets") or {}).get("owned") or []}
    return {
        "pets": pet_.view(character),
        "max_owned": pet_.MAX_OWNED,
        "wild": [
            {"name": a["name"], "description": a.get("description", ""), "tier": int(a.get("tier", 1)),
             "temperament": a.get("temperament", ""), "dc": pet_.tame_dc(a),
             "knack": pet_.KNACKS[pet_.knack_of(a["name"], a.get("description", ""))]["text"], "owned": a["name"] in owned}  # fmt: skip
            for a in pet_.animals_here(store, here)
        ],
        "seller": pet_.seller(store, town, clk.read(store)["day"]) if town else [],
        "town": town["name"] if town else None,
        "rations": food.rations_in(character),
        "tame_food": pet_.TAME_FOOD,
    }


def pet_tame(store: WorldStore, dice: Dice, animal_name: str) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    animal = next((a for a in pet_.animals_here(store, _party_hex(store)) if a["name"].lower() == animal_name.lower()), None)
    if not animal:
        raise PlayError("No such animal lives here")
    if len(pet_.of(character)["owned"]) >= pet_.MAX_OWNED:
        raise PlayError(f"You can keep {pet_.MAX_OWNED} pets. Let one go first.")
    if food.take(character, pet_.TAME_FOOD) < pet_.TAME_FOOD:
        raise PlayError("You need a ration to tempt it")
    dc = pet_.tame_dc(animal)
    d20 = dice.roll("1d20").total
    mod = check_modifier(character, "Animal Handling")
    play["turn"] += 1
    if d20 + mod >= dc:
        pet = pet_.make(animal, "tamed")
        pet_.adopt(character, pet)
        line = f"You hold out a ration and wait. The {animal['name']} creeps closer, eats, and stays. (Animal Handling {d20}{mod:+d} vs DC {dc}: tamed.)"
    else:
        line = f"The {animal['name']} snatches the ration and is gone. (Animal Handling {d20}{mod:+d} vs DC {dc}.)"
    store.add_message("pet", line, {"tame": animal["name"]}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return view(store)


def pet_buy(store: WorldStore, sale_id: str) -> dict[str, Any]:
    play, character = _require(store)
    town = shop.settlement_here(store)
    sale = next((x for x in (pet_.seller(store, town, clk.read(store)["day"]) if town else []) if x["id"] == sale_id), None)
    if not sale:
        raise PlayError("That animal is no longer for sale")
    if int(character.get("gold", 0)) < sale["price"]:
        raise PlayError(f"It costs {sale['price']} gold")
    pet = pet_.make(sale["animal"], "bought")
    try:
        pet_.adopt(character, pet)
    except ValueError as e:
        raise PlayError(str(e)) from e
    character["gold"] = int(character["gold"]) - sale["price"]
    play["turn"] += 1
    store.add_message("pet", f"You buy a {pet['species']} in {town['name']} for {sale['price']} gold.", {"bought": pet["id"]}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return view(store)


def pet_manage(store: WorldStore, pet_id: str, action: str, name: str = "") -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    try:
        if action == "activate":
            pet_.set_active(character, pet_id)
        elif action == "rest":
            pet_.set_active(character, None)
        elif action == "release":
            gone = pet_.release(character, pet_id)
            store.add_message("pet", f"You let {gone['name']} go.", {}, play["turn"])
        elif action == "rename":
            pet_.rename(character, pet_id, name)
        else:
            raise PlayError("Unknown pet action")
    except ValueError as e:
        raise PlayError(str(e)) from e
    _save_character(store, character)
    return pets_view(store)


# ---- renown and squires (app/play/renown.py, app/play/squires.py) -----------------------


def renown_view(store: WorldStore) -> dict[str, Any]:
    _, character = _require(store)
    regions = {r["id"]: r for r in store.list_entities("region")}
    here = ren.region_here(store)
    town = shop.settlement_here(store)
    return {
        **ren.view(character, regions, here["id"] if here else None),
        "squire": sq_.view(character),
        "town": town["name"] if town else None,
        "hire_cost": sq_.HIRE_COST,
        "wage": sq_.WAGE,
        "errands": sq_.ERRANDS,
        "ration_price": sq_.RATION_PRICE,
        "pack": [i for i in character.get("inventory", []) if not i.get("equipped")],
        "can_draft": bool(sq_.ready_to_promote(character) and town and pty.companion_room(store, ADVENTURE.get()) > 0),
    }


def renown_buy(store: WorldStore, buff: str) -> dict[str, Any]:
    play, character = _require(store)
    region = ren.region_here(store)
    if not region:
        raise PlayError("Stand in a region to call on its favour")
    try:
        new = ren.buy(character, region["id"], buff)
    except ValueError as e:
        raise PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message(
        "renown",
        f"{region['name']} remembers you: {ren.BUFFS[buff]['label']} rank {new} ({ren.describe(buff, new)} here).",
        {"region_id": region["id"], "buff": buff, "rank": new},
        play["turn"],
    )
    _save_character(store, character)
    store.set_meta("play", play)
    return renown_view(store)


def squire_action(store: WorldStore, action: str, item_id: str = "", qty: int = 0) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    try:
        if action == "hire":
            if not town:
                raise PlayError("Hire a squire in a town")
            name, people = sq_.name_for(store, town)
            sq = sq_.hire(character, name, people, town, int(clk.read(store)["day"]))
            line = f"{sq['name']}, a young {people} of {town['name']}, takes your coin and shoulders a pack."
        elif action == "dismiss":
            line = f"{sq_.dismiss(character)} bows, and heads home."
        elif action == "give":
            got = sq_.give(character, item_id, qty or None)
            line = f"{character['squire']['name']} takes {got['name']}" + (f" ×{got['qty']}" if got["qty"] > 1 else "") + "."
        elif action == "take":
            got = sq_.take(character, item_id, qty or None)
            line = f"You take {got['name']}" + (f" ×{got['qty']}" if got["qty"] > 1 else "") + " back."
        elif action in sq_.ERRANDS:
            sq_.send(character, action, qty)
            mins = sq_.ERRAND_SECONDS // 60
            line = f"{character['squire']['name']} sets off: {sq_.ERRANDS[action].lower()}. Back in about {mins} minutes."
        else:
            raise PlayError("No such order")
    except sq_.SquireError as e:
        raise PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("squire", line, {"action": action}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return renown_view(store)


async def squire_promote(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    """A seasoned squire asks to join as a companion: the DM writes them up, and they wait to
    be recruited like anyone found in town."""
    play, character = _trading(store)
    if not sq_.ready_to_promote(character):
        raise PlayError(f"Your squire needs {sq_.PROMOTE_AFTER} errands behind them first")
    if pty.companion_room(store, ADVENTURE.get()) < 1:
        raise PlayError(f"Your party is full: {pty.MAX_SIZE} at most, companions included")
    town = shop.settlement_here(store)
    if not town:
        raise PlayError("Talk it over in a town")
    sq = character["squire"]
    if sq["pack"]:
        raise PlayError("Take your things from their pack first")
    story = f"hired in {sq['from']}, ran {sq['errands']} errands for the player and carried their pack on the road."
    candidate = await comp.draft_companion(llm, store, character, town, known={"name": sq["name"], "people": sq["people"], "story": story})
    old = play.get("candidate_id")
    if old:
        store.delete_character(old)
    play["candidate_id"] = candidate["id"]
    character.pop("squire", None)
    play["turn"] += 1
    store.add_message("squire", f"{sq['name']} asks to fight beside you as an equal. Recruit them to say yes.", {"candidate": candidate["id"]}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return view(store)


# ---- manpower (app/play/manpower.py) ----------------------------------------------------


def _manpower_on(store: WorldStore) -> None:
    from app.worldgen.settings import addon_on

    if not addon_on(store, "manpower"):
        raise PlayError("This world was made without the Manpower and armies add-on")


def manpower_view(store: WorldStore) -> dict[str, Any]:
    _manpower_on(store)
    play, character = _require(store)
    town = shop.settlement_here(store)
    day = int(clk.read(store)["day"])
    people = [
        {"id": n["id"], "name": n["name"], "role": n["data"].get("role", ""),
         "affinity": int(rep_.standing(store, n["id"])["affinity"])}  # fmt: skip
        for n in store.list_entities("npc")
        if town and n["data"].get("settlement_id") == town["id"] and n["data"].get("status") != "dead"
    ]
    leaders = {x["id"] for x in mp_.of(character)["leaders"]}
    return {
        **mp_.view(character, _party(store, play), town, day),
        "captives": (play.get("captives") or {}).get("names") or [],
        "people_here": [dict(p, leads=p["id"] in leaders, willing=p["affinity"] >= mp_.CONVINCE_AT) for p in people],
        "convince_at": mp_.CONVINCE_AT,
    }


def manpower_action(store: WorldStore, action: str, n: int = 0, job: str = "") -> dict[str, Any]:
    _manpower_on(store)
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    day = int(clk.read(store)["day"])
    m = mp_.of(character)
    m.setdefault("day", day)
    try:
        if action in ("recruit", "mercs"):
            if not town:
                raise PlayError("Recruit in a town")
            got = mp_.recruit(character, town, day, n or 1, mercs=action == "mercs")
            line = f"{got} {'mercenaries sign' if action == 'mercs' else 'people of ' + town['name'] + ' sign'} on with you."
        elif action == "free":
            names = (play.get("captives") or {}).get("names") or []
            if not names:
                raise PlayError("You hold no captives")
            stayed = mp_.free_captives(character, len(names), random.Random())
            play["captives"] = None
            line = f"You cut the captives loose. {stayed} of {len(names)} choose to stay and work for you."
        elif action == "assign":
            got = mp_.assign(character, job, n, _party_hex(store), len(_party(store, play)))
            line = f"{got} of your people now work at {mp_.JOBS[job].lower()}."
        elif action in ("dismiss", "dismiss_mercs"):
            got = mp_.dismiss(character, n or 1, mercs=action == "dismiss_mercs")
            line = f"You let {got} {'mercenaries' if action == 'dismiss_mercs' else 'people'} go."
        elif action == "collect":
            got_items = mp_.collect(store, character)
            if not got_items:
                raise PlayError("The stores are empty")
            line = "You take in your people's stores."
        else:
            raise PlayError("No such order")
    except mp_.ManpowerError as e:
        raise PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("manpower", line, {"action": action}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return manpower_view(store)


def manpower_convince(store: WorldStore, dice: Dice, npc_id: str) -> dict[str, Any]:
    """Ask a named NPC who likes you to lead some of your people (Persuasion)."""
    _manpower_on(store)
    play, character = _require(store)
    town = shop.settlement_here(store)
    npc = store.get_entity(npc_id)
    if not npc or not town or npc["data"].get("settlement_id") != town["id"]:
        raise PlayError("They aren't here")
    affinity = int(rep_.standing(store, npc_id)["affinity"])
    if affinity < mp_.CONVINCE_AT:
        raise PlayError(f"{npc['name']} doesn't know you well enough to follow you")
    asked = mp_.of(character).setdefault("asked", {})
    day = int(clk.read(store)["day"])
    if asked.get(npc_id) == day:
        raise PlayError(f"{npc['name']} wants a day to think it over")
    asked[npc_id] = day
    dc = max(5, mp_.CONVINCE_DC - (affinity - mp_.CONVINCE_AT) // 5)
    d20 = dice.roll("1d20").total
    mod = check_modifier(character, "Persuasion")
    play["turn"] += 1
    if d20 + mod >= dc:
        try:
            mp_.add_leader(character, npc)
        except mp_.ManpowerError as e:
            raise PlayError(str(e)) from e
        line = f"{npc['name']} agrees to lead for you. (Persuasion {d20}{mod:+d} vs DC {dc}.)"
    else:
        line = f"{npc['name']} hears you out, but isn't ready to leave their life here. (Persuasion {d20}{mod:+d} vs DC {dc}.)"
    store.add_message("manpower", line, {"npc": npc_id}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return manpower_view(store)


# ---- building (app/play/building.py) ------------------------------------------------------


def _building_on(store: WorldStore) -> None:
    if not addon_on(store, "building"):
        raise PlayError("This world was made without the Building and guilds add-on")


def building_view(store: WorldStore) -> dict[str, Any]:
    _building_on(store)
    _, character = _require(store)
    return {
        **bld.view(store, character, shop.settlement_here(store), _party_hex(store)),
        "pack": [i for i in character.get("inventory", []) if not i.get("equipped") and not i.get("bound")],
    }


def building_action(
    store: WorldStore, action: str, kind: str = "", building_id: str = "", name: str = "", item_id: str = "", markup: float = 1.0
) -> dict[str, Any]:
    _building_on(store)
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    holding = bld.at(store, town["id"], character["id"]) if town else None
    try:
        if action == "found":
            if town:
                raise PlayError("Found a village out in the open, not inside a settlement")
            h = bld.found(store, character, _party_hex(store), name)
            store.set_lore_discovered(h["settlement_id"])
            line = f"You drive the first stake: {h['name']} is founded."
        elif action == "plot":
            if not town:
                raise PlayError("Buy a plot in a town")
            h = bld.buy_plot(store, character, town)
            line = f"You buy a plot of land in {town['name']}."
        elif action in ("build", "upgrade"):
            if not holding:
                raise PlayError("Stand in your village or on your plot to build")
            b = bld.start(store, character, holding, kind, building_id if action == "upgrade" else "")
            line = f"Work begins on {b['name']} (level {b['work']['to']}): done in {b['work']['until'] - int(clk.read(store)['day'])} day(s)."
        elif action in ("stock", "unstock", "price"):
            if not holding:
                raise PlayError("Stand in your village or on your plot")
            if action == "stock":
                got = bld.stock(character, holding, building_id, item_id)
                line = f"You put {got['name']} on the shelves."
            elif action == "unstock":
                got = bld.unstock(character, holding, building_id, item_id)
                line = f"You take {got['name']} back off the shelves."
            else:
                m = bld.set_markup(holding, building_id, markup)
                line = f"Prices set at {round(m * 100)}% of their worth."
            bld._save(store, holding)
        elif action == "collect":
            if not holding:
                raise PlayError("Stand in your village to take from its store")
            n = bld.collect(character, holding)
            if not n:
                raise PlayError("The store is empty")
            bld._save(store, holding)
            line = f"You take {n} rations from the store."
        else:
            raise PlayError("No such order")
    except bld.BuildError as e:
        raise PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("building", line, {"action": action}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return building_view(store)


# ---- guilds and cities (app/play/guilds.py) ------------------------------------------------


def guild_view(store: WorldStore) -> dict[str, Any]:
    _building_on(store)
    _, character = _require(store)
    return {
        **gld.view(store, character, shop.settlement_here(store)),
        "pack": [i for i in character.get("inventory", []) if not i.get("equipped") and not i.get("bound")],
        "idle_people": mp_.idle(character) if character.get("manpower") else 0,
        "manpower_on": addon_on(store, "manpower"),
    }


def guild_action(
    store: WorldStore, action: str, name: str = "", target: str = "", n: int = 0, rank: str = ""
) -> dict[str, Any]:
    _building_on(store)
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    day = int(clk.read(store)["day"])
    g = gld.of_hero(store, character["id"])
    try:
        if action == "found":
            town = shop.settlement_here(store)
            if not town:
                raise PlayError("Found a guild in a town")
            g = gld.found(store, character, name, town)
            line = f"You found the guild {g['name']} in {town['name']}."
        elif action == "join":
            g = gld.join(store, character, target)
            line = f"You join {g['name']} as a recruit."
        else:
            if not g:
                raise PlayError("You aren't in a guild")
            if action == "leave":
                gone = gld.leave(store, g, character["id"])
                line = f"You leave {g['name']}." + (" With no one left, it is no more." if gone else "")
                g = None if gone else g
            elif action == "invite":
                hero = store.get_character(target)
                if not hero:
                    raise PlayError("No such hero")
                gld.invite(store, g, character["id"], hero)
                line = f"You invite {hero['name']} to {g['name']}."
            elif action == "rank":
                gld.set_rank(g, character["id"], target, rank)
                line = f"{g['members'][target]['name']} is now {rank}."
            elif action == "deposit":
                line = f"You put {gld.deposit_gold(g, character, n)} gold in the guild bank."
            elif action == "withdraw":
                line = f"You take {gld.withdraw_gold(g, character, n)} gold from the guild bank."
            elif action == "vault_in":
                line = f"You leave {gld.vault_in(g, character, target)['name']} in the guild vault."
            elif action == "vault_out":
                line = f"You take {gld.vault_out(g, character, target)['name']} from the guild vault."
            elif action == "donate":
                if not addon_on(store, "manpower"):
                    raise PlayError("This world has no manpower add-on")
                line = f"You give {gld.donate_people(g, character, n)} of your people to the guild."
            elif action == "quest":
                done = gld.do_quest(store, g, character, target)
                lost = f" {done['lost']} soldiers fell." if done.get("lost") else ""
                if done.get("won", True):
                    line = f"Guild quest done: {done['quest']['text']} (+{done['renown']} guild renown).{lost}"
                else:
                    line = f"Your army was beaten: {done['quest']['text']} failed.{lost}"
            elif action == "buff":
                r = gld.buy_buff(g, character["id"], target)
                line = f"{g['name']} spends renown: {gld.CITY_BUFFS[target]['label']} rank {r}."
            elif action == "charter":
                h = bld.all_(store).get(target)
                if not h:
                    raise PlayError("No such village")
                gld.charter(store, g, character, h)
                line = f"{h['name']} is chartered as the city of {g['name']}."
            elif action == "tax":
                city = gld.city_of(store, g)
                if not city or city["owner"] != character["id"]:
                    raise PlayError("Only the city's founder sets its taxes")
                t = gld.set_tax(city, n)
                bld._save(store, city)
                line = f"Taxes in {city['name']} set at {t}%."
            else:
                raise PlayError("No such order")
            if g and action != "quest":  # a quest notes itself
                gld.note(g, line, day)
    except (gld.GuildError, mp_.ManpowerError) as e:
        raise PlayError(str(e)) from e
    if g:
        gld.save(store, g)
    play["turn"] += 1
    store.add_message("guild", line, {"action": action}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return guild_view(store)


# ---- armies and war (app/play/armies.py) -------------------------------------------------


def army_view(store: WorldStore) -> dict[str, Any]:
    _manpower_on(store)
    play, character = _require(store)
    companions = len(_party(store, play))
    region = ren.region_here(store)
    g = arm.garrison(store, region["id"]) if region else None
    mine_ = arm.banner(store, character)["id"] if (g and g["ruler"] and g["ruler"]["data"].get("player_banner")) else None
    day = int(clk.read(store)["day"])
    last = (character.get("manpower") or {}).get("last_battle")
    return {
        "soldiers": arm.soldiers(character),
        "strength": arm.strength(character, companions),
        "commanders": arm.commanders(character, companions),
        "region": {
            "id": region["id"],
            "name": region["name"],
            "ruler": g["ruler"]["name"] if g["ruler"] else None,
            "garrison": g["strength"] if g["ruler"] else 0,
            "ours": bool(g["ruler"] and g["ruler"]["id"] == mine_),
        }
        if region and g
        else None,
        "ready": last is None or day - int(last) >= arm.WAR_COOLDOWN,
        "battles": list((character.get("manpower") or {}).get("battles") or [])[:10],
    }


async def army_attack(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    """March on the faction that rules the region the party stands in."""
    _manpower_on(store)
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    region = ren.region_here(store)
    if not region:
        raise PlayError("Stand in the region you mean to take")
    g = arm.garrison(store, region["id"])
    ruler = g["ruler"]
    if not ruler:
        raise PlayError(f"No one rules {region['name']}: there's nothing to take")
    flag = ruler["data"].get("player_banner")
    if flag and flag in (character["id"], (gld.of_hero(store, character["id"]) or {}).get("id")):
        raise PlayError(f"{region['name']} is already yours")
    power = arm.strength(character, len(_party(store, play)))
    if not arm.soldiers(character):
        raise PlayError("You have no army: put some of your people on the army job")
    m = mp_.of(character)
    day = int(clk.read(store)["day"])
    if m.get("last_battle") is not None and day - int(m["last_battle"]) < arm.WAR_COOLDOWN:
        raise PlayError("Your army needs a day to recover")
    result = arm.battle(random.Random(), power, int(g["strength"]))
    dead = arm.lose_soldiers(character, result["loss"])
    m["last_battle"] = day
    took = False
    if result["won"]:
        flag = arm.banner(store, character)
        took = arm.take_region(store, region["id"], flag["id"]) > 0
    rep_.apply_changes(store, [RepChange(who=ruler["name"], change=arm.ANGER, reason=f"attacked {region['name']}")], day)
    text = await arm.report(llm, store, region["name"], ruler["name"], result, dead, took)
    m["battles"] = ([{"day": day, "where": region["name"], "foe": ruler["name"], "won": result["won"], "lost": dead, "report": text}]
                    + list(m.get("battles") or []))[:20]  # fmt: skip
    play["turn"] += 1
    store.add_message("war", text, {"won": result["won"], "region_id": region["id"], "took": took}, play["turn"])
    if took:
        store.add_message("war", f"{region['name']} now answers to your banner.", {"region_id": region["id"]}, play["turn"])
    store.log_event("battle", {"region_id": region["id"], "won": result["won"], "lost": dead})
    _save_character(store, character)
    store.set_meta("play", play)
    return view(store)


# ---- ships (app/play/ships.py) --------------------------------------------------------------


def ships_view(store: WorldStore) -> dict[str, Any]:
    play, character = _require(store)
    town = shop.settlement_here(store)
    here = _party_hex(store)
    day = int(clk.read(store)["day"])
    yard = bool(town and any(b["type"] == "shipyard" and int(b["level"]) >= 1 for b in (bld.at(store, town["id"], character["id"]) or {}).get("buildings", [])))
    return {
        "ships": ships_.view(character, day),
        "port": town["name"] if ships_.is_port(store, town) else None,
        "for_sale": ships_.for_sale(store, town),
        "shipyard": yard,
        "build": [{"type": k, "label": t["label"], "gold": round(t["price"] * ships_.BUILD_SHARE), "wood": t["price"] // 40,
                   "metal": t["price"] // 120, "days": ships_.BUILD_DAYS[k]} for k, t in ships_.TYPES.items()] if yard else [],  # fmt: skip
        "sailing": bool(play.get("fleet")),
        "can_sail": "" if play.get("fleet") else ships_.fleet_problem(store, _heroes(store), here, day),
        "at_sea": bool(here and (store.get_hexes([tuple(here)]) or [{}])[0].get("terrain") in ships_.WATER),
        "crew_needed": ships_.crew_needed(character),
    }


def ship_action(store: WorldStore, action: str, ship_id: str = "", kind: str = "", name: str = "") -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    here = _party_hex(store)
    day = int(clk.read(store)["day"])
    try:
        if action == "buy":
            if not town:
                raise PlayError("Buy ships at a port")
            s = ships_.buy(store, character, town, kind, name.strip()[:40])
            line = f"You buy {s['name']}, a {ships_.TYPES[kind]['label'].lower()}, in {town['name']}."
        elif action == "sell":
            if not town:
                raise PlayError("Sell ships at a port")
            line = f"You sell a ship for {ships_.sell(store, character, town, ship_id)} gold."
        elif action == "choose":
            line = f"{ships_.choose(character, ship_id)['name']} is now the ship you sail."
        elif action == "repair":
            if not ships_.is_port(store, town):
                raise PlayError("Repair ships at a port")
            line = f"Shipwrights make your ship whole for {ships_.repair(character, ship_id, here)} gold."
        elif action == "order":
            h = bld.at(store, town["id"], character["id"]) if town else None
            if not h or not any(b["type"] == "shipyard" and int(b["level"]) >= 1 for b in h["buildings"]):
                raise PlayError("Order ships at your own shipyard")
            if kind not in ships_.TYPES:
                raise PlayError("No such ship")
            s = ships_.order(character, kind, here, day, name.strip()[:40])
            line = f"Your shipyard lays down {s['name']}: ready on day {s['ready_day']}."
        elif action == "sail":
            if play.get("fleet"):
                raise PlayError("You're already under sail")
            problem = ships_.fleet_problem(store, _heroes(store), here, day)
            if problem:
                raise PlayError(problem)
            play["fleet"] = {"since": day}
            line = "You go aboard and set sail: pick a destination over the water."
        elif action == "ashore":
            if not play.get("fleet"):
                raise PlayError("You aren't at sea")
            cell = (store.get_hexes([tuple(here)]) or [{}])[0] if here else {}
            if cell.get("terrain") in ships_.WATER:
                raise PlayError("Sail to a shore first")
            play["fleet"] = None
            line = "You go ashore; your ships ride at anchor here."
        else:
            raise PlayError("No such order")
    except ships_.ShipError as e:
        raise PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("travel", line, {"ship": action}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return ships_view(store)


# ---- Artifacts of Power (app/play/artifacts.py) --------------------------------------------


def _artifacts_on(store: WorldStore) -> None:
    if not addon_on(store, "artifacts_of_power"):
        raise PlayError("This world was made without the Artifacts of Power add-on")


def artifacts_view(store: WorldStore) -> dict[str, Any]:
    _artifacts_on(store)
    _, character = _require(store)
    reg = arts.registry(store)
    return {
        **arts.view(character),
        "world": [
            {"boss": e["boss"], "name": e["name"], "slot": e["slot"], "held": e["held"],
             "chance": round(arts.chance(e) * 100, 2), "kills": e["kills"]}  # fmt: skip
            for e in reg.values()
        ],
    }


async def artifact_action(
    llm: LLMService, store: WorldStore, action: str, item_id: str = "", index: int = 0,
    name: str = "", slot: str = "", description: str = "",
) -> dict[str, Any]:  # fmt: skip
    _artifacts_on(store)
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    item = next((i for i in character.get("inventory") or [] if i["id"] == item_id and i.get("artifact")), None)
    try:
        if action == "design":
            made = arts.design(character, name, slot, description)
            line = f"You shape {made['name']}: an artifact of your own, ready to grow with you."
        elif not item:
            raise PlayError("You don't have that artifact")
        elif action == "tier":
            opts = await arts.offer(llm, store, character, item)
            line = f"{item['name']} drinks the essence. Choose how it changes: " + "; ".join(o["name"] for o in opts) + "."
        elif action == "evolve":
            chosen = arts.evolve(item, index)
            line = f"{item['name']} evolves: {chosen['name']}. {chosen['text']}"
        else:
            raise PlayError("No such order")
    except arts.ArtifactError as e:
        raise PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("loot", line, {"artifact": action}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return artifacts_view(store)


# ---- mounts (app/play/mounts.py) ---------------------------------------------------------


def mounts_view(store: WorldStore) -> dict[str, Any]:
    play, character = _require(store)
    town = shop.settlement_here(store)
    towns = {t["id"]: t["name"] for t in store.list_entities("settlement")}
    lair = mnt.mythic_at(store, _party_hex(store))
    won = (store.get_world_meta("mythic_won") or {}).get(lair["id"], []) if lair else []
    return {
        "mounts": [
            {**m, "stable": towns.get(m.get("stabled_at") or "", None), "sell": mnt.sell_price(m),
             "rent": mnt.RENT.get(m["rarity"], 2) if m.get("stabled_at") else 0}  # fmt: skip
            for m in mnt.owned(character)
        ],
        "horns": [i for i in character.get("inventory") or [] if i.get("kind") == "horn"],
        "pace": mnt.speed([character, *_fellows(store, character)]),
        "town": town["name"] if town else None,
        "stable_here": mnt.has_stable(town),
        "for_sale": mnt.stablemaster(town, clk.read(store)["day"]) if mnt.has_stable(town) else [],
        "owed": upkeep_.owes(character),
        "mythic": {**lair, "won": character["id"] in won} if lair else None,
        "mythic_known": [{k: m[k] for k in ("name", "region", "level", "hex")} for m in mnt.mythic_lairs(store)],
    }


def mount_action(store: WorldStore, action: str, mount_id: str = "") -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    try:
        if action == "ride":
            line = mnt.ride(store, character, mount_id, owes=upkeep_.owes(character) > 0)
        elif action == "dismount":
            mnt.dismount(character)
            line = "You go on foot."
        elif action == "stable":
            line = mnt.stable(store, character, mount_id)
        elif action == "buy":
            sale = next((m for m in mnt.stablemaster(town, clk.read(store)["day"]) if m["id"] == mount_id), None) if town else None
            if not sale:
                raise ValueError("That mount is no longer for sale")
            if int(character.get("gold", 0)) < sale["price"]:
                raise ValueError(f"It costs {sale['price']} gold")
            character["gold"] = int(character["gold"]) - sale["price"]
            bought = {**sale, "id": uuid.uuid4().hex[:10]}
            line = f"You buy {bought['name']} for {sale['price']} gold. " + mnt.take_in(store, character, bought, _party_hex(store))
        elif action == "sell":
            if not mnt.has_stable(town):
                raise ValueError("Only a stablemaster buys mounts")
            m = next((x for x in mnt.owned(character) if x["id"] == mount_id), None)
            if not m:
                raise ValueError("You don't have that mount")
            if m.get("mythic"):
                raise ValueError("A mythic mount is bound to you: it won't go to anyone else")
            price = mnt.sell_price(m)
            itm.remove_item(character, m["id"])
            character["gold"] = int(character.get("gold", 0)) + price
            line = f"You sell {m['name']} for {price} gold."
        elif action == "horn":
            horn = next((i for i in character.get("inventory") or [] if i["id"] == mount_id and i.get("kind") == "horn"), None)
            if not horn:
                raise ValueError("You don't have that horn")
            itm.remove_item(character, horn["id"])
            beast = mnt.make(horn["rarity"], random.Random())
            line = f"You blow the horn, and {beast['name'].lower()} answers. " + mnt.take_in(store, character, beast, _party_hex(store))
        else:
            raise ValueError("Unknown action")
    except ValueError as e:
        raise PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("mount", line, {}, play["turn"])
    _save_character(store, character)
    store.set_meta("play", play)
    return view(store)


async def mythic_fight(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    """Challenge the mythic beast whose lair the party stands in."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError(fight_busy(play))
    lair = mnt.mythic_at(store, _party_hex(store))
    if not lair:
        raise PlayError("No mythic beast lives here")
    if character["id"] in (store.get_world_meta("mythic_won") or {}).get(lair["id"], []):
        raise PlayError(f"{lair['name']} already bowed to you")
    spec = {"name": lair["name"], "threat": "boss", "count": 1, "description": lair["description"],
            "attack_name": lair["attack_name"], "hp_mult": mnt.MYTHIC_HP}  # fmt: skip
    fight = _new_card_fight(store, play, character, [spec], dice, foe_level=lair["level"])
    fight.battle["mythic_mount"] = {k: lair[k] for k in ("id", "name", "description")}
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message("combat", f"{lair['name']} rears up. Only one who masters it can ride it.", {"mythic": lair["id"]}, play["turn"])
    _open_fight(store, play, character, fight)
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    return await _finish(llm, store, play, character)


def lair_view(store: WorldStore) -> dict[str, Any] | None:
    """The great foe whose lair the party stands in, if any."""
    boss = bosses.at(store, _party_hex(store))
    if not boss:
        return None
    return {**bosses.marker(boss), "description": boss["description"], "region": boss["region"]}


def grind_well(store: WorldStore, dice: Dice) -> dict[str, Any]:
    """Drink from a charged well: a short rest for the party that doesn't count against the
    day's two."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    spot = grd.spot_at(store, _party_hex(store))
    g = play.get("grind") or {}
    if not spot or g.get("spot") != spot["id"] or not g.get("well"):
        raise PlayError(f"The well isn't full: beat {grd.BOSS_EVERY} fights in a row here to fill it")
    parts = _breather(store, play, character, dice)
    g["well"] = False
    play["turn"] += 1
    store.add_message(
        "rest",
        f"You drink from the well at {spot['name']}. " + ("; ".join(parts) + "." if parts else "Nobody needed it."),
        {"short": True, "grind": spot["id"]},
        play["turn"],
    )
    store.set_meta("play", play)
    return view(store)


async def long_rest(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("You can't rest during a fight")
    if not long_rest_ready(store):
        raise PlayError(
            "You've had your long rest today. The next is possible from tomorrow "
            f"(day {clk.read(store)['day'] + 1}; a game day is an hour of real time)."
        )
    in_town = bool(shop.settlement_here(store))
    meals = [food.rest(character, in_town)]
    for ally in _party(store, play):  # companions eat from the hero's pack
        if food.hunger(ally) and (in_town or food.take(character, 1)):
            food.set_hunger(ally, 0)
            meals.append(f"{ally['name']} eats well and is no longer hungry.")
    for fellow in _fellows(store, character):
        meals.append(food.rest(fellow, in_town))
    healed = character["max_hp"] - character["hp"]
    character["hp"] = character["max_hp"]
    _rest_powers(store, character)
    cst.rest(character, long=True)
    for ally in (*_fellows(store, character), *_party(store, play)):
        ally["hp"] = ally["max_hp"]
        _rest_powers(store, ally)
        cst.rest(ally, long=True)
        _save_character(store, ally)
    day = clk.read(store)["day"]
    play["long_rest_day"] = day
    play["turn"] += 1
    play["pending_check"] = None
    note = f" and recover {healed} HP" if healed else ""
    fed = " ".join(m for m in meals if m)
    store.add_message(
        "rest",
        f"You take a long rest{note}. It's {clk.label(store).lower()}." + (f" {fed}" if fed else ""),
        {"healed": healed},
        play["turn"],
    )
    _save_character(store, character)
    store.set_meta("play", play)
    store.log_event("long_rest", {"healed": healed, "day": day})
    await _companion_paths(llm, store, play)
    await _camp_scene(llm, store, play, character)
    return await _finish(llm, store, play, character)


LODGING = 1  # gold per person per day
MAX_PASS_DAYS = 14


async def pass_time(
    llm: LLMService, store: WorldStore, days: int, rng: random.Random | None = None, alone: bool = True
) -> dict[str, Any]:
    """Wait days in a town: rest, heal and let the world move. No DM call.

    The world's clock is everyone's, so this only works when nobody else is in the world.
    """
    play, character = _require(store)
    if not alone:
        raise PlayError(
            "Other players are in this world, so you can't skip time: it passes on its own, "
            "a day for every hour of real time."
        )
    if play["mode"] == "combat":
        raise PlayError("You can't wait out a fight")
    days = max(1, min(MAX_PASS_DAYS, int(days)))
    town = shop.settlement_here(store)
    if not town:
        raise PlayError("Pass time in a settlement, where there's a roof and a bed")
    if wld.is_ruined(store, town):
        raise PlayError(f"There's no shelter left in {town['name']}")
    party = _party(store, play)
    cost = days * LODGING * (1 + len(party))
    if int(character.get("gold", 0)) < cost:
        raise PlayError(f"Lodging for {days} days costs {cost} gold; you have {character.get('gold', 0)}")
    character["gold"] = int(character["gold"]) - cost
    character["hp"] = character["max_hp"]
    _rest_powers(store, character)
    cst.rest(character, long=True)
    for ally in party:
        ally["hp"] = ally["max_hp"]
        _rest_powers(store, ally)
        cst.rest(ally, long=True)
        _save_character(store, ally)
    day = clk.skip_days(store, days)
    play["long_rest_day"] = day
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message(
        "rest",
        f"You spend {days} {'day' if days == 1 else 'days'} in {town['name']} ({cost} gold for lodging). "
        f"Morning of day {day}.",
        {"days": days, "cost": cost},
        play["turn"],
    )
    store.set_meta("play", play)
    store.log_event("pass_time", {"days": days, "day": day})
    clk.new_days(store, days, rng)
    play = get_play(store) or play  # the news may have moved the turn on
    return await _finish(llm, store, play, character)


async def _camp_scene(
    llm: LLMService, store: WorldStore, play: dict[str, Any], character: dict[str, Any]
) -> None:
    """Around the fire: one companion talks. The first time, they bring up their own quest."""
    party = _party(store, play)
    if not party:
        return
    for c in party:  # companions who joined before personal quests existed get theirs now
        if not qst.personal_of(store, c["id"]):
            qst.add_personal(store, c, int(character.get("level", 1)))
    hidden = [c for c in party if (q := qst.personal_of(store, c["id"])) and q["status"] == "hidden"]
    if hidden:
        speaker = hidden[0]
    else:
        speaker = party[int(play.get("camp_count", 0)) % len(party)]
    play["camp_count"] = int(play.get("camp_count", 0)) + 1
    quest = qst.personal_of(store, speaker["id"])
    if quest and quest["status"] == "hidden":
        steps = "; ".join(o["text"] for o in quest["objectives"])
        topic = (
            f"{speaker['name']} opens up about their goal ({speaker['companion']['goal']}) and asks the player "
            f"for help with it: {quest['title']} ({steps})."
        )
    else:
        others = [o["name"] for o in party if o["id"] != speaker["id"]]
        topic = (
            f"{speaker['name']} talks about something on their mind: the road so far, their past, or "
            + (f"how they feel about {others[0]}." if others else "what they think of the player.")
        )
    task = (
        f"CAMP SCENE during the long rest. {topic} Keep it short and in their voice, and end on a question "
        "or a pause the player can answer. In 'companions', give their reaction to simply being heard out "
        "(usually 0 or +1)."
    )
    try:
        scene = await dm_camp(llm, store, character, _party_hex(store), task, party)
    except LLMError:
        log.warning("The DM couldn't write the camp scene", exc_info=True)
        return
    store.add_message("camp", scene.narration, {"id": speaker["id"], "name": speaker["name"]}, play["turn"])
    _react(store, play, scene.companions)
    if quest and quest["status"] == "hidden" and any(c["id"] == speaker["id"] for c in _party(store, play)):
        qst.reveal(store, speaker["id"], play["turn"])
    play["suggestions"] = [f"Answer {speaker['name']}"]
    store.set_meta("play", play)


# ---- gear ------------------------------------------------------------------------------


def _with_gear_notes(character: dict[str, Any] | None) -> dict[str, Any] | None:
    """The sheet for the screen: each worn item's slot, and each accessory's feats."""
    if not character:
        return character
    from app.play.cards import feats

    level = int(character.get("level", 1))
    inv = []
    for item in character.get("inventory") or []:
        extra: dict[str, Any] = {}
        if item.get("equipped") and item.get("kind") in itm.WEARABLE:
            extra["slot"] = itm.slot_of(item)
        if item.get("kind") in feats.OPTIONS:
            extra["feats"] = [{"name": f["name"], "text": f["text"]} for f in feats.of_item(item, level)]
        inv.append({**item, **extra} if extra else item)
    return {**character, "inventory": inv}


def equip(store: WorldStore, item_id: str, on: bool, slot: str | None = None) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("No time to change gear in the middle of a fight")
    try:
        note = itm.equip(character, item_id, on, slot)
    except ValueError as exc:
        raise PlayError(str(exc)) from exc
    _save_character(store, character)
    store.log_event("equip", {"item_id": item_id, "on": on, "note": note})
    return view(store)


async def use_item(
    llm: LLMService, dice: Dice, store: WorldStore, item_id: str
) -> dict[str, Any]:
    play, character = _require(store)
    item = next((i for i in character.get("inventory", []) if i["id"] == item_id), None)
    if item is None:
        raise PlayError("You don't have that")
    if item["kind"] != "consumable":
        raise PlayError(
            "You can't use that here; tell the DM what you do with it instead"
        )
    if character["hp"] >= character["max_hp"]:
        raise PlayError("You're already at full health")
    if play["mode"] == "combat" and play.get("combat"):
        raise PlayError("In a fight, use your belt from the fight panel")
    itm.remove_item(character, item_id, 1)
    play["turn"] += 1
    roll = dice.roll(item["heal"])
    healed = min(roll.total * hp_scale(character), character["max_hp"] - character["hp"])
    character["hp"] += healed
    store.add_message(
        "loot",
        f"You {'eat' if item.get('food') else 'drink'} {item['name']}: {roll.detail}{_times(character)}, healing {healed} HP.",
        {"roll": roll.to_dict()},
        play["turn"],
    )
    _save_character(store, character)
    store.set_meta("play", play)
    return view(store)


def learn_scroll(store: WorldStore, item_id: str) -> dict[str, Any]:
    """Read a technique scroll: its card joins the hero's collection for good."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("No time to study in the middle of a fight")
    try:
        card = loot_.learn(character, item_id)
    except loot_.LootError as exc:
        raise PlayError(str(exc)) from exc
    _save_character(store, character)
    store.add_message("power", f"You study the scroll and learn {card['name']}: a new card for your deck.", {"card": card["id"]}, play["turn"])
    return view(store)


def salvage_item(store: WorldStore, item_id: str, into: str = "gold") -> dict[str, Any]:
    """Break down gear or a scroll for gold, or gear for crafting materials."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    try:
        note = loot_.salvage(store, character, item_id, into)
    except loot_.LootError as exc:
        raise PlayError(str(exc)) from exc
    _save_character(store, character)
    store.add_message("loot", note, {}, play["turn"])
    return view(store)


def drop_item(store: WorldStore, item_id: str) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    try:
        gone = itm.remove_item(character, item_id, 10**6)
    except ValueError as exc:
        raise PlayError(str(exc)) from exc
    store.add_message("loot", f"You leave {_count(gone)} behind.", {}, play["turn"])
    _save_character(store, character)
    return view(store)


# ---- shops -----------------------------------------------------------------------------


def _trading(store: WorldStore) -> tuple[dict[str, Any], dict[str, Any]]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("The shops are shut while you're fighting for your life")
    return play, character


def shop_view(store: WorldStore) -> dict[str, Any]:
    _, character = _trading(store)
    try:
        return shop.view(store, character)
    except shop.ShopError as exc:
        raise PlayError(str(exc)) from exc


def shop_trade(
    store: WorldStore, action: str, item_id: str, qty: int = 1
) -> dict[str, Any]:
    play, character = _trading(store)
    try:
        if action == "buy":
            done = shop.buy(store, character, item_id, qty)
            text = f"You buy {_count(done['item'])} for {done['cost']} gold."
        else:
            done = shop.sell(store, character, item_id, qty)
            text = f"You sell {_count(done['item'])} for {done['earned']} gold."
    except ValueError as exc:  # ShopError is a ValueError
        raise PlayError(str(exc)) from exc
    store.add_message("trade", text, {"action": action}, play["turn"])
    store.log_event(
        "trade",
        {"action": action, "item": done["item"]["name"], "qty": done["item"]["qty"]},
    )
    _save_character(store, character)
    return {"state": view(store), "shop": shop.view(store, character)}


def shop_haggle(store: WorldStore, dice: Dice) -> dict[str, Any]:
    """A Persuasion roll for a better price today. No model call: the dice decide."""
    play, character = _trading(store)
    try:
        here = shop.get_shop(store)
        day = int((store.get_meta("clock") or {}).get("day", 1))
        if (here.get("haggle") or {}).get("day") == day:
            raise shop.ShopError("You've already haggled here today")
        bonus = shop.haggle_bonus(store, character)
        roll = dice.d20(bonus)
        done = shop.haggle(store, character, roll)
    except ValueError as exc:
        raise PlayError(str(exc)) from exc
    pct = round(abs(1 - done["factor"]) * 100)
    verdict = "Success" if done["success"] else "Failure"
    outcome = (
        f"{here['keeper'] or 'The trader'} knocks {pct}% off for the rest of the day."
        if done["success"]
        else f"{here['keeper'] or 'The trader'} takes offence: prices are {pct}% higher today."
    )
    check = {"skill": "persuasion", "label": "Persuasion", "dc": shop.HAGGLE_DC, "reason": "haggle", "mode": "normal", "modifier": bonus}
    play["turn"] += 1
    store.add_message(
        "roll",
        f"Persuasion check (DC {shop.HAGGLE_DC}) to haggle: {roll.detail}. {verdict}. {outcome}",
        {"roll": roll.to_dict(), "check": check, "success": done["success"], "natural": done["natural"], "note": outcome},
        play["turn"],
    )
    store.set_meta("play", play)
    store.log_event("haggle", {"total": roll.total, "factor": done["factor"]})
    return {"state": view(store), "shop": shop.view(store, character)}


async def shop_specials(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    _, character = _trading(store)
    try:
        await shop.write_specials(llm, store)
        return shop.view(store, character)
    except shop.ShopError as exc:
        raise PlayError(str(exc)) from exc


def _count(item: dict[str, Any]) -> str:
    return f"{item['qty']} × {item['name']}" if item["qty"] > 1 else item["name"]


# ---- companions -----------------------------------------------------------------------


async def find_companion(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    """Look for someone in this settlement willing to join you."""
    play, character = _trading(store)
    if pty.companion_room(store, ADVENTURE.get()) < 1:
        raise PlayError(f"Your party is full: {pty.MAX_SIZE} at most, companions included")
    settlement = shop.settlement_here(store)
    if not settlement:
        raise PlayError("Look for companions in a settlement")
    if wld.is_ruined(store, settlement):
        raise PlayError(f"{settlement['name']} is in ruins. No one here is looking for work.")
    if rep_.town_standing(store, settlement) <= rep_.NO_RECRUITS_AT:
        raise PlayError(
            f"No one in {settlement['name']} wants to travel with you. Mend your reputation here first."
        )
    old = play.get("candidate_id")
    candidate = await comp.draft_companion(llm, store, character, settlement)
    if old:
        store.delete_character(old)
    play["candidate_id"] = candidate["id"]
    store.set_meta("play", play)
    store.log_event(
        "companion_candidate", {"id": candidate["id"], "name": candidate["name"]}
    )
    return view(store)


def recruit(store: WorldStore) -> dict[str, Any]:
    play, character = _trading(store)
    cid = play.get("candidate_id")
    candidate = store.get_character(cid) if cid else None
    if not candidate:
        raise PlayError("There's no one waiting to join you")
    if pty.companion_room(store, ADVENTURE.get()) < 1:
        raise PlayError(f"Your party is full: {pty.MAX_SIZE} at most, companions included")
    candidate["companion"]["status"] = "active"
    candidate["companion"]["joined_day"] = (store.get_meta("clock") or {}).get("day", 1)
    candidate["hp"] = candidate["max_hp"]
    for other in _party(store, play):  # they size each other up
        candidate["companion"].setdefault("bonds", {})[other["id"]] = comp.initial_bond(candidate, other)
        other["companion"].setdefault("bonds", {})[cid] = comp.initial_bond(other, candidate)
        _save_character(store, other)
    _save_character(store, candidate)
    qst.add_personal(store, candidate, int(character.get("level", 1)))
    play["companions"] = [*play.get("companions", []), cid]
    play["candidate_id"] = None
    party = pty.party_of(store, character["id"])
    if party and character["id"] != party["id"]:  # they leave with whoever recruited them
        parties = dict(store.get_world_meta(pty.PARTIES) or {})
        brought = parties[party["id"]].setdefault("brought", {})
        brought[character["id"]] = [*brought.get(character["id"], []), cid]
        store.set_world_meta(pty.PARTIES, parties)
    play["turn"] += 1
    store.add_message(
        "companion_joined",
        f"{candidate['name']} joins your party.",
        {"id": cid},
        play["turn"],
    )
    store.add_message(
        "companion",
        candidate["companion"]["pitch"],
        {"name": candidate["name"], "id": cid},
        play["turn"],
    )
    store.set_meta("play", play)
    store.log_event("companion_joined", {"id": cid, "name": candidate["name"]})
    return view(store)


def part_ways(store: WorldStore, companion_id: str | None = None) -> dict[str, Any]:
    """Turn down the candidate, or ask a companion to leave."""
    play, _ = _trading(store)
    if companion_id is None or companion_id == play.get("candidate_id"):
        cid = play.get("candidate_id")
        if not cid:
            raise PlayError("There's no one waiting to join you")
        store.delete_character(cid)
        play["candidate_id"] = None
        store.set_meta("play", play)
        return view(store)
    if companion_id not in play.get("companions", []):
        raise PlayError("They aren't travelling with you")
    c = store.get_character(companion_id)
    play["companions"] = [x for x in play["companions"] if x != companion_id]
    play["turn"] += 1
    if c:
        c["companion"]["status"] = "parted"
        _save_character(store, c)
        qst.drop_personal(store, companion_id, play["turn"])
        store.add_message(
            "companion_left",
            f"You part ways with {c['name']}.",
            {"id": companion_id},
            play["turn"],
        )
    store.set_meta("play", play)
    store.log_event("companion_parted", {"id": companion_id})
    return view(store)


def standings(store: WorldStore) -> list[dict[str, Any]]:
    _, character = _require(store)
    day = int((store.get_meta("clock") or {}).get("day", 1))
    level = int(character.get("level", 1))
    titled = {t["id"]: t["title"] for t in rep_.titles(store)}
    wanted = {w["id"] for w in rep_.wanted_by(store)}
    rows = rep_.all_standings(store)
    for r in rows:
        r["title"] = titled.get(r["id"])
        r["wanted"] = r["id"] in wanted
        r["fine"] = rep_.fine_terms(store, r["id"], level, day)
    return rows


def pay_fine(store: WorldStore, entity_id: str) -> dict[str, Any]:
    """Buy back some goodwill from a town or faction. Gold only: no model call."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Settle the fight first")
    day = int((store.get_meta("clock") or {}).get("day", 1))
    level = int(character.get("level", 1))
    terms = rep_.fine_terms(store, entity_id, level, day)
    if terms and terms["ready"] and terms["cost"] > int(character.get("gold", 0)):
        raise PlayError(f"The fine is {terms['cost']} gold; you have {character.get('gold', 0)}")
    try:
        paid = rep_.pay_fine(store, entity_id, level, day)
    except ValueError as exc:
        raise PlayError(str(exc)) from exc
    character["gold"] = int(character["gold"]) - paid["cost"]
    entity = store.get_entity(entity_id)
    play["turn"] += 1
    store.add_message(
        "reputation",
        f"You pay {entity['name']} a fine of {paid['cost']} gold. They think a little better of you.",
        {"change": 1, "id": entity_id, "fine": paid["cost"]},
        play["turn"],
    )
    _save_character(store, character)
    store.set_meta("play", play)
    store.log_event("fine", {"id": entity_id, "cost": paid["cost"]})
    return {"state": view(store), "standing": standings(store)}


# ---- quests ------------------------------------------------------------------------


# ---- subclasses -------------------------------------------------------------------


def subclass_options(store: WorldStore) -> dict[str, Any]:
    """The subclasses the hero could take now (or has), with their abilities' numbers."""
    from app.characters.book import described, tier_cap

    _, character = _require(store)
    klass = _class_of(store, character)
    ruleset = pw.ruleset_of(store, character)
    return {
        "due": sub_.due(character),
        "level": sub_.SUBCLASS_LEVEL,
        "hero_level": sub_.SUBCLASS_HERO_LEVEL,
        "class": {"id": character["class"]["id"], "name": character["class"]["name"]},
        "current": character.get("subclass"),
        "max_tier": tier_cap(klass.get("data", {}).get("role", "martial")),
        "effects": list(abl.EFFECTS),
        "conditions": list(abl.RIDER_CONDITIONS),
        "subclasses": [
            {
                "id": s["id"],
                "name": s["name"],
                "description": s["data"].get("description", ""),
                "features": s["data"].get("features", []),
                "abilities": described(klass, s["data"].get("abilities") or [], ruleset),
            }
            for s in sub_.subclasses_of(store, character["class"]["id"])
        ],
    }


async def subclass_draft(llm: LLMService, store: WorldStore, concept: str) -> dict[str, Any]:
    from app.characters.book import described

    _, character = _require(store)
    try:
        form = await sub_.draft(llm, store, character["class"]["id"], concept)
    except sub_.SubclassError as e:
        raise PlayError(str(e)) from e
    form["abilities"] = described(_class_of(store, character), form["abilities"], pw.ruleset_of(store, character))
    return form


def choose_subclass(store: WorldStore, subclass_id: str | None, form: dict[str, Any] | None) -> dict[str, Any]:
    """Take a subclass: an existing one by id, or a new one from the player's form. No model call."""
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Finish the fight first")
    if not sub_.due(character):
        raise PlayError(
            f"{character['name']} already follows the {character['subclass']['name']}"
            if character.get("subclass")
            else f"Subclasses open at level {sub_.SUBCLASS_HERO_LEVEL}"
        )
    try:
        if form is not None:
            subclass_id = sub_.save(store, character["class"]["id"], form)["id"]
        if not subclass_id:
            raise sub_.SubclassError("Pick a subclass or make one")
        chosen = sub_.choose(store, character, subclass_id)
    except sub_.SubclassError as e:
        raise PlayError(str(e)) from e
    learned = abl.refresh_powers(character, pw.progression_of(store, character), pw.ruleset_of(store, character))
    play["turn"] += 1
    gains = "".join(f" You gain {x['name']}." for x in chosen["data"].get("features", []) + learned)
    store.add_message(
        "level",
        f"{character['name']} takes up the path of the {chosen['name']}.{gains}",
        {"subclass": character["subclass"], "powers": [p["name"] for p in learned]},
        play["turn"],
    )
    _save_character(store, character)
    store.set_meta("play", play)
    store.log_event("subclass_chosen", {"id": character["id"], "subclass": chosen["id"]})
    return view(store)


def quest_marker(store: WorldStore, quest_id: str, place_id: str | None) -> dict[str, Any]:
    """Pin a quest to a place on the map, or clear its marker. No model call."""
    _require(store)
    try:
        qst.set_marker(store, quest_id, place_id)
    except ValueError as e:
        raise PlayError(str(e)) from e
    return view(store)


def notice_board(store: WorldStore) -> dict[str, Any]:
    """The notice board of the settlement the party stands in. No model call."""
    _, character = _require(store)
    town = shop.settlement_here(store)
    if not town:
        return {"town": None, "jobs": []}
    day = clk.read(store)["day"]
    return {"town": town["name"], "jobs": brd.board(store, town, day, int(character.get("level", 1)))}


def take_job(store: WorldStore, job_id: str) -> dict[str, Any]:
    play, character = _require(store)
    if play["mode"] == "combat":
        raise PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    if not town:
        raise PlayError("There's no notice board out here")
    try:
        brd.take(store, town, clk.read(store)["day"], job_id, character, play["turn"])
    except ValueError as e:
        raise PlayError(str(e)) from e
    _save_character(store, character)
    store.set_meta("play", play)
    return view(store)


def quest_action(store: WorldStore, quest_id: str, action: str) -> dict[str, Any]:
    """Accept, decline or abandon a quest. No model call: the DM hears of it next turn."""
    play, _ = _require(store)
    fn = {"accept": qst.accept, "decline": qst.decline, "abandon": qst.abandon}.get(action)
    if fn is None:
        raise PlayError("Accept, decline or abandon")
    try:
        fn(store, quest_id, play["turn"])
    except ValueError as e:
        raise PlayError(str(e)) from e
    return view(store)
