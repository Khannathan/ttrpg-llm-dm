"""Upkeep: one number for the gold the player gains or loses each game day.

Every system that earns or costs gold by the day adds a line here (``SOURCES``): stable
rent, wages for your manpower, plot taxes and building upkeep cost; shops and cities you
own earn. The play screen shows the net ("+42 gold a day") with the breakdown on hover,
and beside it the rations the party eats on each travel day. A game day is an hour of
real time.

A source is a function (store, character) -> list of {"label", "amount"} lines; negative
amounts cost. Later stages register theirs with ``source``.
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
    return 1 + len(play.get("companions") or [])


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
        "note": "" if lines else "Nothing earns or costs you gold by the day yet: stables, hirelings, shops and land will.",
    }
