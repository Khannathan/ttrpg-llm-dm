"""Rations on the road.

Every travel day each hero eats a ration, and feeds their companions from the same pack.
Without one, the hungry one forages: a Survival check (DC by the land); a failure leaves
them Hungry. Hungry stacks up to ``MAX_HUNGER``, and each stack takes ``CUT`` of their
maximum HP until a long rest with food (in a settlement, or eating a ration) ends it.

The cut is kept on the sheet (``hunger_cut``) so ending it gives back exactly what it took,
whatever levels came between.
"""

from __future__ import annotations

from typing import Any

from app.rules import items as itm

MAX_HUNGER = 3
CUT = 0.10
FORAGE_DC = {
    "plains": 10, "forest": 10, "jungle": 11, "hills": 12, "swamp": 13, "badlands": 14,
    "mountains": 14, "tundra": 15, "desert": 16,
}  # fmt: skip
DEFAULT_DC = 12


def rations_in(sheet: dict[str, Any]) -> int:
    return sum(int(i.get("qty", 1)) for i in sheet.get("inventory") or [] if i.get("base") == "rations")


def take(sheet: dict[str, Any], n: int) -> int:
    """Eat up to ``n`` rations from the pack. Returns how many were eaten."""
    eaten = 0
    for item in list(sheet.get("inventory") or []):
        if eaten >= n:
            break
        if item.get("base") != "rations":
            continue
        k = min(n - eaten, int(item.get("qty", 1)))
        itm.remove_item(sheet, item["id"], k)
        eaten += k
    return eaten


def hunger(sheet: dict[str, Any]) -> int:
    return int(sheet.get("hunger", 0))


def set_hunger(sheet: dict[str, Any], n: int) -> None:
    """Set Hungry stacks, moving max HP by exactly what the stacks take."""
    n = max(0, min(MAX_HUNGER, int(n)))
    cut = int(sheet.get("hunger_cut", 0))
    full = int(sheet["max_hp"]) + cut
    new_cut = round(full * CUT * n)
    sheet["max_hp"] = max(1, full - new_cut)
    sheet["hp"] = min(int(sheet["hp"]), sheet["max_hp"])
    sheet["hunger"] = n
    sheet["hunger_cut"] = new_cut
    if not n:
        sheet.pop("hunger", None)
        sheet.pop("hunger_cut", None)


def forage_dc(terrain: str) -> int:
    return FORAGE_DC.get(terrain, DEFAULT_DC)


def feed(
    sheet: dict[str, Any], mouths: list[dict[str, Any]], days: int, terrain: str, roll: Any
) -> list[str]:
    """``days`` on the road: ``sheet`` feeds itself and ``mouths`` (its companions) from its
    pack, and anyone without food forages each day. ``roll(sheet, dc)`` makes a Survival
    check and returns True on success. Changes the sheets; returns lines for the log."""
    lines: list[str] = []
    eaters = [sheet, *mouths]
    short = {id(s): 0 for s in eaters}
    eaten = 0
    for _ in range(max(0, int(days))):
        for s in eaters:
            if take(sheet, 1):
                eaten += 1
                continue
            if roll(s, forage_dc(terrain)):
                continue
            short[id(s)] += 1
    if eaten:
        lines.append(f"{sheet['name']}'s party eats {eaten} ration{'s' if eaten != 1 else ''}.")
    for s in eaters:
        if short[id(s)]:
            before = hunger(s)
            set_hunger(s, before + short[id(s)])
            if hunger(s) > before:
                lines.append(f"{s['name']} goes hungry: Hungry {hunger(s)} ({hunger(s) * 10}% less max HP until a long rest with food).")
    return lines


def rest(sheet: dict[str, Any], in_town: bool) -> str:
    """A long rest: food ends Hungry. In a settlement there's always a meal; elsewhere it
    takes a ration from the pack."""
    if not hunger(sheet):
        return ""
    if in_town or take(sheet, 1):
        set_hunger(sheet, 0)
        return f"{sheet['name']} eats well and is no longer hungry."
    return f"{sheet['name']} has nothing to eat and stays hungry."
