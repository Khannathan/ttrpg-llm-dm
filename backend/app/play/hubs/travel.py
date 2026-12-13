"""Travel over the map: routes, the road, encounters, arriving.

Part of the play session (see ``app.play.session``, which re-exports every name)."""

from __future__ import annotations

import random
import os
import time
from typing import Any
from app.llm.client import LLMError
from app.llm.structured import LLMService
from app.play import fog
from app.play import naval
from app.play import ships as ships_
from app.play import reputation as rep_
from app.play import world as wld
from app.play import parties as pty
from app.play import narrate as nar
from app.play import rations as food
from app.play import mounts as mnt
from app.play.dm import check_modifier, dm_scene, dm_turn
from app.play.travel import Terrain, plan_ambush, reveal_route, roll_encounter
from app.rules.dice import Dice
from app.storage.world_store import ADVENTURE, WorldStore
from app.worldgen import people as ppl
from app.play.hubs import core as _core
from app.play.hubs import fights as _fights
from app.play.hubs import story as _story


SECS_PER_ROAD_DAY = 20.0  # real seconds per day on the road
ARRIVE_SLACK = 1.0  # seconds: a client's clock may run a little ahead


def route_preview(store: WorldStore, dest: list[int]) -> dict[str, Any]:
    _core._require(store)
    _, route = _plan(store, dest)
    return {**route.to_dict(), "destination": _place_name(store, dest), "secs": round(seconds_per_day() * route.days)}


def _plan(store: WorldStore, dest: list[int]):
    here = _core._party_hex(store)
    if not here:
        raise _core.PlayError("The party isn't on the map")
    revealed = {tuple(h) for h in fog.seen(store)}
    sailing = bool((_core.get_play(store) or {}).get("fleet"))
    if tuple(dest) not in revealed and not sailing:  # a ship may sail into unmapped waters
        raise _core.PlayError("You can only travel to places you've seen on the map")
    fleet = ships_.fleet(_heroes(store)) if sailing else None
    terrain = Terrain(store.load_map(), store.get_meta("map_size"), rough=_agility(store), fleet=fleet)
    route = terrain.route(tuple(here), tuple(dest))
    if route is None:
        raise _core.PlayError(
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
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("You can't travel in the middle of a fight")
    if (play.get("vesper") or {}).get("run"):
        raise _core.PlayError("Leave the abbey before travelling")
    terrain, route = _plan(store, dest)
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
            fleet_sheets = [character, *_core._fellows(store, character)]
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
        pace = mnt.speed([character, *_core._fellows(store, character)])
        days = mnt.travel_days(days, pace)
    journey = {
        "dest": list(dest),
        "from": list(route.path[0]),
        "path": [list(p) for p in path],
        "regions": list(route.regions),
        "days": days,
        "encounter": encounter,
        "hunters": hunters,
        "shut": shut["id"] if shut else None,
        "sea_lines": sea_lines,
    }
    secs = round(seconds_per_day() * days, 1)
    if secs <= 0:
        return await _arrive(llm, dice, store, play, character, journey, rng)
    now = time.time()
    journey.update(started=now, arrive_at=now + secs, secs=secs)
    play["journey"] = journey
    play["turn"] += 1
    play["pending_check"] = None
    origin = _place_name(store, journey["from"]) or "the wilds"
    target = _place_name(store, list(dest)) or "the spot you picked"
    day_word = "day" if days == 1 else "days"
    verb = "set sail" if sailing else "set out"
    store.add_message(
        "travel",
        f"You {verb} from {origin} for {target}: {days} {day_word} on the road.",
        {"journey": True, "path": journey["path"], "days": days, "secs": secs},
        play["turn"],
    )
    _core._save_character(store, character)
    store.set_meta("play", play)
    return _core.view(store)


def seconds_per_day() -> float:
    """Real seconds a day on the road takes (TTRPG_TRAVEL_SECS; 0 = arrive at once)."""
    return max(0.0, float(os.environ.get("TTRPG_TRAVEL_SECS", SECS_PER_ROAD_DAY)))


def on_road(play: dict[str, Any] | None) -> dict[str, Any] | None:
    """Where an unfinished journey stands now: its hex and seconds left (None if none)."""
    j = (play or {}).get("journey")
    if not j:
        return None
    total = max(0.1, float(j["secs"]))
    done = min(1.0, max(0.0, (time.time() - float(j["started"])) / total))
    at = j["path"][min(len(j["path"]) - 1, int(done * (len(j["path"]) - 1)))]
    return {
        "dest": j["dest"],
        "path": j["path"],
        "days": j["days"],
        "hex": at,
        "progress": round(done, 3),
        "left": max(0, round(float(j["arrive_at"]) - time.time(), 1)),
        "trouble": bool(j.get("encounter")),
    }


async def arrive(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    """The journey's time is up: the party reaches the end of the road (or trouble)."""
    play, character = _core._require(store, road=True)
    j = play.get("journey")
    if not j:
        raise _core.PlayError("You aren't on the road")
    if time.time() < float(j["arrive_at"]) - ARRIVE_SLACK:
        raise _core.PlayError(f"Still on the road: {round(float(j['arrive_at']) - time.time())} seconds to go")
    play["journey"] = None
    return await _arrive(llm, dice, store, play, character, j, random.Random())


async def _arrive(
    llm: LLMService,
    dice: Dice,
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    j: dict[str, Any],
    rng: random.Random,
) -> dict[str, Any]:
    """The rest of a journey: the party moves, sees the land, eats, and meets what waits."""
    seen = nar.visited(store, play, character)  # before the hero moves (older saves seed from here)
    dest = j["dest"]
    path = [tuple(p) for p in j["path"]]
    days = int(j["days"])
    encounter = j.get("encounter")
    hunters = j.get("hunters")
    shut = store.get_entity(j["shut"]) if j.get("shut") else None
    sea_lines = list(j.get("sea_lines") or [])
    sailing = bool(play.get("fleet"))
    regions = {e["id"]: e for e in store.list_entities("region")}
    route_regions = list(j.get("regions") or [])
    size = store.get_meta("map_size")
    fog.reveal(store, reveal_route(size, path, []))
    end = list(path[-1])
    store.set_meta("party", {"hex": end})
    from app.worldgen import continents as ct

    first_here = ct.touch(store, end)
    if first_here:
        store.add_message("travel", first_here, {"landed": True})
    if sailing:
        ships_.move([character], end)
        for fellow in _core._fellows(store, character):
            ships_.move([fellow], end)
            _core._save_character(store, fellow)
    # The world's clock runs in real time; one party's journey doesn't move it.

    origin = _place_name(store, list(j["from"])) or "the wilds"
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
    through = ", ".join(regions[r]["name"] for r in route_regions if r in regions)

    # Places passed on the way go into the codex.
    on_path = {tuple(p) for p in path}
    for kind in ("settlement", "poi"):
        for e in store.list_entities(kind):
            h = e["data"].get("hex")
            if h and tuple(h) in on_path:
                store.set_lore_discovered(e["id"])
    for r in route_regions:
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
    if settlement and not encounter:
        from app.play.hubs import companions as _cmp

        _cmp.chatter(store, play, "arrive", place=settlement["name"], hero=character["name"].split()[0])
    store.log_event(
        "travel",
        {
            "from": list(j["from"]),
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
            fight = _fights._new_naval_fight(store, play, character, encounter["sea"], dice)
        else:
            fight = _fights._new_fight(store, play, character, specs, dice)
        task = (
            f"The party travelled from {origin} towards {target} through {through or 'the wilds'}. On day "
            f"{encounter['day']}, in {where}, they are attacked by exactly these foes: {_fights._foe_roster(fight)}. "
            "Describe the ambush in one or two short paragraphs, ending as the fight begins. Do not resolve "
            "any attacks or say who wins."
        )
        party = _core._party(store, play)
        if party:
            task += f" {', '.join(c['name'] for c in party)} travels with the player."
        try:
            scene = await dm_scene(llm, store, character, end, task)
            store.add_message("dm", scene.narration, {}, play["turn"])
            _core.discover(store, [], scene.narration, play["turn"])
        except LLMError:
            _core.log.warning("The DM couldn't describe the ambush", exc_info=True)
        play["pending_check"] = None
        _fights._open_fight(store, play, character, fight)
        if fight.status != "active":
            await _fights._end_combat(llm, store, play, character, fight, dice)
        return await _fights._finish(llm, store, play, character)

    if encounter:  # a world from before regional foes: the DM picks the ambushers
        turn = await dm_turn(llm, store, character, end, task, _core._party(store, play))
        fight = _story._apply_turn(store, play, character, turn, dice, allow_check=False, allow_combat=True)
        if fight and fight.status != "active":
            await _fights._end_combat(llm, store, play, character, fight, dice)
        return await _fights._finish(llm, store, play, character)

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
        party = _core._party(store, play)
        if party:
            task += f" {', '.join(c['name'] for c in party)} travels with the player."
        try:
            scene = await dm_scene(llm, store, character, end, task)
            store.add_message("dm", scene.narration, {}, play["turn"])
            _core.discover(store, [], scene.narration, play["turn"])
        except LLMError:
            _core.log.warning("The DM couldn't describe the arrival", exc_info=True)
    if not shut:
        nar.mark_visited(play, end)
        _story._track_quests(store, play, character, "arrive", hex_=end)
    play["suggestions"] = _story.suggest(store, character, [f"Look around {here_name}" if here_name else "Look around"])
    return await _fights._finish(llm, store, play, character)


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

    lines = food.feed(character, _core._party(store, play), days, terrain, forage)
    for ally in _core._party(store, play):
        _core._save_character(store, ally)
    for fellow in _core._fellows(store, character):
        lines += food.feed(fellow, [], days, terrain, forage)
        _core._save_character(store, fellow)
    return " ".join(lines)
