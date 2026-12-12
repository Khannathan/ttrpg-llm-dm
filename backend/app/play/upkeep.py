"""Upkeep: one number for the gold the player gains or loses each game day.

Every system that earns or costs gold by the day adds a line here (``SOURCES``): stable
rent, wages for your manpower, plot taxes and building upkeep cost; shops and cities you
own earn. The play screen shows the net ("+42 gold a day") with the breakdown on hover,
and beside it the rations the party eats on each travel day. A game day is an hour of
real time.

A source is a function (store, character) -> list of {"label", "amount"} lines; negative
amounts cost. A line marked ``settled`` was already paid as it happened (shop sales): it
counts in the shown net but ``collect`` doesn't pay it again. Later stages register theirs with ``source``.
"""

from __future__ import annotations

from typing import Any, Callable

from app.storage.world_store import WorldStore

Line = dict[str, Any]
SOURCES: list[Callable[[WorldStore, dict[str, Any]], list[Line]]] = []


def source(fn: Callable[[WorldStore, dict[str, Any]], list[Line]]) -> Callable[[WorldStore, dict[str, Any]], list[Line]]:
    SOURCES.append(fn)
    return fn


def rations_per_day(store: WorldStore, character: dict[str, Any]) -> int:
    """One ration per hero and companion for each day on the road."""
    play = store.get_meta("play") or {}
    out = 1
    for cid in play.get("companions") or []:  # benched companions eat at camp, not on the road
        c = store.get_character(cid)
        out += bool(c and c.get("companion", {}).get("status") == "active")
    return out


def daily(store: WorldStore, character: dict[str, Any]) -> dict[str, Any]:
    from app.play import market
    from app.play import rations as food

    lines: list[Line] = []
    for fn in SOURCES:
        lines += [x for x in fn(store, character) if x.get("amount")]
    net = sum(int(x["amount"]) for x in lines)
    return {
        "net": net,
        "lines": lines,
        "coin": market.coin(store),
        "rations": rations_per_day(store, character),
        "rations_held": food.rations_in(character),
        "days_of_food": food.rations_in(character) // max(1, rations_per_day(store, character)),
        "hungry": food.hunger(character),
        "owed": owes(character),
        "note": "" if lines else "Nothing earns or costs you gold by the day yet: stables, hirelings, shops and land will.",
    }


@source
def _stables(store: WorldStore, character: dict[str, Any]) -> list[Line]:
    from app.play import mounts

    return mounts.rent_lines(store, character)


@source
def _squire(store: WorldStore, character: dict[str, Any]) -> list[Line]:
    from app.play import squires

    return squires.wage_lines(character)


@source
def _manpower(store: WorldStore, character: dict[str, Any]) -> list[Line]:
    from app.play import manpower

    return manpower.upkeep_lines(character) if character.get("manpower") else []


@source
def _holdings(store: WorldStore, character: dict[str, Any]) -> list[Line]:
    from app.play import building

    return building.upkeep_lines(store, character) if character.get("id") else []


@source
def _cities(store: WorldStore, character: dict[str, Any]) -> list[Line]:
    from app.play import guilds

    return guilds.upkeep_lines(store, character) if character.get("id") else []


@source
def _sailors(store: WorldStore, character: dict[str, Any]) -> list[Line]:
    from app.play import ships

    return ships.wage_lines(store, character) if character.get("ships") else []


def owes(character: dict[str, Any]) -> int:
    return int(character.get("upkeep_owed", 0))


def collect(store: WorldStore, character: dict[str, Any]) -> int:
    """Settle upkeep for every game day since the last time: add the net to the purse. What
    the purse can't pay is owed (and paid first from later gold). Returns days settled."""
    from app.play import clock as clk

    day = int(clk.read(store)["day"])
    last = character.get("upkeep_day")
    if last is None:
        character["upkeep_day"] = day
        return 0
    days = day - int(last)
    if days <= 0:
        return 0
    character["upkeep_day"] = day
    lines = daily(store, character)["lines"]
    # Lines marked "settled" (shop sales) were paid as they happened; they show in the net only.
    net = sum(int(x["amount"]) for x in lines if not x.get("settled")) * days
    gold = int(character.get("gold", 0)) + net - owes(character)
    character["gold"] = max(0, gold)
    if gold < 0:
        character["upkeep_owed"] = -gold
    else:
        character.pop("upkeep_owed", None)
    return days
