"""Grinding while you're away: the game plays a party's grind spot fights by itself.

A player standing on a grind spot whose party is strong enough (average card power at
least the spot's offline figure, 1.5 times its recommended) can leave the party grinding.
Nothing happens while any of the party's players is here. Once they've all gone, the world's
ticker plays one fight every ``FIGHT_EVERY_S`` (half the pace of playing it yourself), for
up to ``MAX_HOURS``, and only while the host's PC (the server) is on: time the server was
off doesn't count. The game plays every hand, uses no potions, finds half as much, and never
lets a hero die: it stops before a fight when anyone is below a quarter of their HP, and a
lost fight ends the run with everyone left at a quarter. A charged well is drunk at once.
When a player comes back the run stops, and a "While you were away" report waits for them.

The run lives in the adventure's ``play["away"]``; world meta ``away_runs`` lists the
adventures with one, so the ticker finds them in a world nobody is looking at.
"""

from __future__ import annotations

import math
import random
import time
from typing import Any

from app.play import grind as grd
from app.play import loot as loot_
from app.play import session as ses
from app.play.cards import engine as ceng
from app.play.cards import style as cstyle
from app.rules.dice import Dice
from app.storage.world_store import WorldStore

FIGHT_EVERY_S = 240  # one fight per 4 minutes: half the pace of playing them yourself
MAX_HOURS = 12
STOP_BELOW = 0.25  # nobody starts a fight below a quarter of their HP
DROP_FACTOR = 0.5  # drops come half as often
OFF_GAP_S = 120.0  # a longer gap between ticks: the server was off, and that time doesn't count
MAX_LISTED = 40  # items named in the report
RUNS = "away_runs"


class AwayError(ValueError):
    """Shown to the player as is."""


def _runs(store: WorldStore) -> list[str]:
    return list(store.get_world_meta(RUNS) or [])


def _mark(store: WorldStore, adventure: str, on: bool) -> None:
    runs = [a for a in _runs(store) if a != adventure]
    if on:
        runs.append(adventure)
    store.set_world_meta(RUNS, runs)


def has_runs(store: WorldStore) -> bool:
    return bool(_runs(store))


def _party_sheets(store: WorldStore, play: dict[str, Any], character: dict[str, Any]) -> list[dict[str, Any]]:
    return [character, *ses._fellows(store, character), *ses._party(store, play)]


def start(store: WorldStore, adventure: str, now: float | None = None) -> dict[str, Any]:
    """Leave the party grinding the spot it stands on. It begins once every player has gone."""
    now = now or time.time()
    play, character = ses._require(store)
    if play["mode"] == "combat":
        raise AwayError("Finish this fight first")
    if (play.get("away") or {}).get("status") == "active":
        raise AwayError("Your party is already set to grind while you're away")
    if cstyle.combat_style(store) != "cards":
        raise AwayError("Grind spots use card fights: switch this world's Fights setting to Cards")
    spot = grd.spot_at(store, ses._party_hex(store))
    if not spot:
        raise AwayError("There's no grind spot here")
    cp = grd.party_cp(_party_sheets(store, play, character))
    if cp is None or cp < spot["offline"]:
        raise AwayError(
            f"Your party's card power ({cp or 0}) is below the {spot['offline']} this spot needs to be left to "
            "the game. Grind it yourself, or come back stronger."
        )
    low = _too_hurt(_party_sheets(store, play, character))
    if low:
        raise AwayError(f"{low} is too hurt to be left fighting. Rest first.")
    play["away"] = {
        "status": "active",
        "spot": spot["id"],
        "name": spot["name"],
        "set_at": now,
        "began": None,
        "until": None,
        "next_at": None,
        "seen": None,
        "fights": 0,
        "won": 0,
        "bosses": 0,
        "wells": 0,
        "xp": 0,
        "gold": 0,
        "items": [],
        "reason": "",
        "ended": None,
    }
    store.set_meta("play", play)
    _mark(store, adventure, True)
    store.add_message(
        "rest",
        f"You leave the party at {spot['name']}. Once you've gone, the game fights here for up to {MAX_HOURS} hours "
        "(one fight every 4 minutes, no potions, half the drops) while the host's PC is on.",
        {"away": "set"},
        play["turn"],
    )
    return play["away"]


def stop(store: WorldStore, adventure: str, reason: str = "You called the party back.") -> dict[str, Any] | None:
    play = store.get_meta("play") or {}
    run = play.get("away")
    if not run or run.get("status") != "active":
        return None
    _finish(store, play, run, reason, time.time())
    store.set_meta("play", play)
    _mark(store, adventure, False)
    return run


def seen(store: WorldStore) -> None:
    """The player has read the report."""
    play = store.get_meta("play") or {}
    if (play.get("away") or {}).get("status") == "done":
        play["away"] = None
        store.set_meta("play", play)


def _too_hurt(sheets: list[dict[str, Any]]) -> str | None:
    for s in sheets:
        if int(s.get("max_hp", 0)) and int(s.get("hp", 0)) < STOP_BELOW * int(s["max_hp"]):
            return s.get("name", "Someone")
    return None


def _finish(store: WorldStore, play: dict[str, Any], run: dict[str, Any], reason: str, now: float) -> None:
    run["status"] = "done"
    run["reason"] = reason
    run["ended"] = now
    if run["fights"]:
        found = f", and found {len(run['items'])} item{'s' if len(run['items']) != 1 else ''}" if run["items"] else ""
        text = (
            f"While you were away, the party fought {run['fights']} time{'s' if run['fights'] != 1 else ''} at "
            f"{run['name']} and won {run['won']}: {run['xp']} XP and {run['gold']} gold each{found}. {reason}"
        )
    else:
        text = f"The party never got started at {run['name']}. {reason}"
    store.add_message("rest", text, {"away": "report"}, play.get("turn", 0))


def tick(store: WorldStore, adventure: str, present: bool, now: float | None = None, rng: random.Random | None = None) -> bool:
    """Play the fights due for one adventure's run. Returns whether anything changed."""
    now = now or time.time()
    rng = rng or random.Random()
    play = store.get_meta("play") or {}
    run = play.get("away")
    if not run or run.get("status") != "active":
        _mark(store, adventure, False)
        return False
    if present:
        if not run["began"]:
            return False  # still here: it starts when they leave
        _finish(store, play, run, "You're back, so the party stops.", now)
        store.set_meta("play", play)
        _mark(store, adventure, False)
        return True
    if not run["began"]:
        run.update(began=now, until=now + MAX_HOURS * 3600, next_at=now + FIGHT_EVERY_S, seen=now)
    gap = now - (run["seen"] or now)
    if gap > OFF_GAP_S:  # the server was off: push everything on by the time it lost
        run["next_at"] += gap
        run["until"] += gap
    run["seen"] = now
    changed = False
    while run["status"] == "active" and run["next_at"] <= min(now, run["until"]):
        _one_fight(store, play, run, rng, now)
        run["next_at"] += FIGHT_EVERY_S
        changed = True
    if run["status"] == "active" and now >= run["until"]:
        _finish(store, play, run, f"{MAX_HOURS} hours are up.", now)
        changed = True
    store.set_meta("play", play)
    if run["status"] != "active":
        _mark(store, adventure, False)
    return changed


def _one_fight(store: WorldStore, play: dict[str, Any], run: dict[str, Any], rng: random.Random, now: float) -> None:
    character = store.get_character(play["character_id"])
    if not character:
        _finish(store, play, run, "The hero is gone.", now)
        return
    spot = grd.get(store, run["spot"])
    if not spot or list(spot["hex"]) != list(ses._party_hex(store) or []):
        _finish(store, play, run, "The party isn't at the spot any more.", now)
        return
    dice = Dice(rng)
    g = ses._grind_state(play, spot["id"], spot["name"])
    if g.get("well"):  # drink while it's there: the game is careful with its heroes
        ses._breather(store, play, character, dice)
        character = store.get_character(play["character_id"]) or character
        g["well"] = False
        run["wells"] += 1
    low = _too_hurt(_party_sheets(store, play, character))
    if low:
        _finish(store, play, run, f"It stopped when {low} fell below a quarter of their HP.", now)
        return
    number = int(g["streak"]) + 1
    specs = grd.fight_specs(spot, number, rng)
    boss = number % grd.BOSS_EVERY == 0 and bool(spot.get("boss"))
    fight = ses._new_card_fight(store, play, character, specs, dice, foe_level=spot["level"])
    battle = fight.battle
    battle["grind"] = {
        "id": spot["id"],
        "name": spot["name"],
        "level": spot["level"],
        "hardest": spot["hardest"],
        "boss_fight": boss,
        "boss_name": spot["boss"]["name"] if spot.get("boss") else "",
    }
    for h in ceng.player_heroes(battle):
        h["auto"] = True  # the game plays every hand
        h["belt"] = []  # and drinks no potions
    ceng.advance(battle, rng)
    run["fights"] += 1
    ses._sync_cards(store, character, fight)
    heroes = [character, *ses._fellows(store, character)]
    allies = ses._party(store, play)
    if battle["status"] == "victory":
        xp = fight.xp_total
        gold = sum(
            dice.roll(ses.LOOT_GOLD[c.threat]).total for c in fight.combatants if c.side == "enemy" and c.threat
        )
        share = gold // len(heroes)
        for h in heroes:
            h["xp"] = int(h.get("xp", 0)) + xp
            h["gold"] = int(h.get("gold", 0)) + share
            h["hp"] = max(1, int(h["hp"]))
            for item in _drops(rng, fight, spot, h["id"]):
                got = ses.itm.add_item(h, item)
                if len(run["items"]) < MAX_LISTED:
                    run["items"].append({"name": got["name"], "rarity": got.get("rarity", "common"), "hero": h["name"]})
        for ally in allies:
            ally["xp"] = int(ally.get("xp", 0)) + xp
            ally["hp"] = max(1, int(ally["hp"]))
            ses._companion_levels(store, play, ally)
        run["won"] += 1
        run["xp"] += xp
        run["gold"] += share
        if boss:
            run["bosses"] += 1
        g["streak"] += 1
        g["won"] = int(g.get("won", 0)) + 1
        if boss:
            g["well"] = True
    else:
        for s in (*heroes, *allies):  # never left for dead: a quarter of their HP, purse intact
            s["hp"] = max(int(s.get("hp", 0)), math.ceil(STOP_BELOW * int(s["max_hp"])))
        g["streak"] = 0
        what = "beaten" if battle["status"] == "defeat" else "driven off"
        _finish(store, play, run, f"Fight {run['fights']} went badly: the party was {what} and stopped to recover.", now)
    for s in (*heroes, *allies):
        ses._save_character(store, s)


def _drops(rng: random.Random, fight: Any, spot: dict[str, Any], hero_id: str) -> list[dict[str, Any]]:
    """Half the usual drops, at the spot's level; a unique only in a region's hardest spot."""
    foes = loot_.fallen(fight)
    found = loot_.roll_drops(rng, foes, int(spot["level"]), hero_id, chance=DROP_FACTOR)
    if spot.get("hardest") and rng.random() < grd.UNIQUE_CHANCE * DROP_FACTOR:
        found.append(loot_.bind(loot_.unique_drop(rng, int(spot["level"])), hero_id))
    return found
