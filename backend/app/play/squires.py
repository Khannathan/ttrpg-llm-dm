"""Squires: a helper hired in a town.

A squire walks behind the hero carrying a pack of their own (``PACK_SLOTS`` more stacks),
and runs errands in real time while the hero plays on:

* sell: takes everything in their pack to the market and comes back with the gold (a
  squire haggles worse than you do: ``SELL_RATE`` of the usual price);
* rations: buys food (``RATION_PRICE`` each) and brings it back to the hero.

An errand takes ``ERRAND_SECONDS`` of real time (a few game hours). A squire costs
``HIRE_COST`` gold to take on and ``WAGE`` gold a game day (upkeep). After
``PROMOTE_AFTER`` errands they have seen enough of the road to ask to join as a full
companion: the DM writes them up (``companion.draft_companion`` with their name), and the
hero recruits them as usual.
"""

from __future__ import annotations

import random
import time
import uuid
from typing import Any

from app.rules import items as itm

HIRE_COST = 50
WAGE = 3
PACK_SLOTS = 14
ERRAND_SECONDS = 600
SELL_RATE = 0.9
RATION_PRICE = 2
MAX_RATIONS = 30
PROMOTE_AFTER = 10
ERRANDS = {
    "sell": "Sell everything in their pack",
    "rations": "Buy rations",
}


class SquireError(ValueError):
    pass


def of(sheet: dict[str, Any]) -> dict[str, Any] | None:
    return sheet.get("squire")


def hire(sheet: dict[str, Any], name: str, people: str, town: dict[str, Any], day: int) -> dict[str, Any]:
    if of(sheet):
        raise SquireError(f"{sheet['squire']['name']} is already your squire")
    if int(sheet.get("gold", 0)) < HIRE_COST:
        raise SquireError(f"Taking on a squire costs {HIRE_COST} gold")
    sheet["gold"] = int(sheet["gold"]) - HIRE_COST
    sheet["squire"] = {
        "id": uuid.uuid4().hex[:10],
        "name": name,
        "people": people,
        "from": town["name"],
        "from_id": town["id"],
        "hired_day": day,
        "errands": 0,
        "pack": [],
        "errand": None,
    }
    return sheet["squire"]


def dismiss(sheet: dict[str, Any]) -> str:
    sq = _here(sheet)
    if sq["pack"]:
        raise SquireError("Take your things from their pack first")
    sheet.pop("squire", None)
    return sq["name"]


def _here(sheet: dict[str, Any]) -> dict[str, Any]:
    sq = of(sheet)
    if not sq:
        raise SquireError("You have no squire")
    if sq.get("errand"):
        raise SquireError(f"{sq['name']} is away on an errand")
    return sq


def used(sq: dict[str, Any]) -> int:
    return len(sq.get("pack") or [])


def give(sheet: dict[str, Any], item_id: str, qty: int | None = None) -> dict[str, Any]:
    """Hand an item from the hero's pack to the squire."""
    sq = _here(sheet)
    item = next((i for i in sheet.get("inventory", []) if i["id"] == item_id), None)
    if not item:
        raise SquireError("You don't have that")
    if item.get("equipped"):
        raise SquireError("Take it off first")
    held = {"inventory": sq["pack"]}
    stacks = any(i["base"] == item["base"] and i["name"] == item["name"] and i["rarity"] == item["rarity"] for i in sq["pack"])
    if used(sq) >= PACK_SLOTS and not (stacks and item["kind"] in ("consumable", "gear", "material")):
        raise SquireError(f"{sq['name']}'s pack is full")
    taken = itm.remove_item(sheet, item_id, qty or item["qty"])
    itm.add_item(held, dict(taken, equipped=False))
    return taken


def take(sheet: dict[str, Any], item_id: str, qty: int | None = None) -> dict[str, Any]:
    """Take an item back from the squire."""
    sq = _here(sheet)
    held = {"inventory": sq["pack"]}
    item = next((i for i in sq["pack"] if i["id"] == item_id), None)
    if not item:
        raise SquireError("They don't have that")
    taken = itm.remove_item(held, item_id, qty or item["qty"])
    itm.add_item(sheet, taken)
    return taken


def send(sheet: dict[str, Any], kind: str, qty: int = 0, now: float | None = None) -> dict[str, Any]:
    """Send the squire off on an errand. Rations are paid for up front."""
    sq = _here(sheet)
    now = now or time.time()
    if kind == "sell":
        wares = [i for i in sq["pack"] if not i.get("bound")]
        if not wares:
            raise SquireError(f"{sq['name']} has nothing to sell")
        errand = {"kind": kind, "until": now + ERRAND_SECONDS}
    elif kind == "rations":
        qty = max(1, min(int(qty or 10), MAX_RATIONS))
        price = qty * RATION_PRICE
        if int(sheet.get("gold", 0)) < price:
            raise SquireError(f"{qty} rations cost {price} gold")
        sheet["gold"] = int(sheet["gold"]) - price
        errand = {"kind": kind, "qty": qty, "until": now + ERRAND_SECONDS}
    else:
        raise SquireError("No such errand")
    sq["errand"] = errand
    return errand


def settle(sheet: dict[str, Any], now: float | None = None) -> list[str]:
    """Bring back a squire whose errand is done. Returns lines for the log."""
    sq = of(sheet)
    if not sq or not sq.get("errand"):
        return []
    now = now or time.time()
    e = sq["errand"]
    if e["until"] > now:
        return []
    sq["errand"] = None
    sq["errands"] = int(sq.get("errands", 0)) + 1
    if e["kind"] == "sell":
        sold = [i for i in sq["pack"] if not i.get("bound")]
        gold = sum(round(itm.sell_price(i) * SELL_RATE) * int(i.get("qty", 1)) for i in sold)
        sq["pack"] = [i for i in sq["pack"] if i.get("bound")]
        sheet["gold"] = int(sheet.get("gold", 0)) + gold
        line = f"{sq['name']} is back from market: sold {len(sold)} lots for {gold} gold."
    else:
        itm.add_item(sheet, itm.make_item("rations", source=sq["name"], qty=int(e["qty"])))
        line = f"{sq['name']} is back with {e['qty']} rations."
    if sq["errands"] == PROMOTE_AFTER:
        line += f" {sq['name']} lingers: they have a question for you about the road ahead."
    return [line]


def ready_to_promote(sheet: dict[str, Any]) -> bool:
    sq = of(sheet)
    return bool(sq) and not sq.get("errand") and int(sq.get("errands", 0)) >= PROMOTE_AFTER


def wage_lines(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    sq = of(sheet)
    return [{"label": f"Squire {sq['name']}'s wage", "amount": -WAGE}] if sq else []


def name_for(store: Any, town: dict[str, Any], rng: random.Random | None = None) -> tuple[str, str]:
    """A local name and people for a new squire."""
    from app.worldgen import names as nm

    rng = rng or random.Random()
    races = store.list_entities("race")
    local = [r for r in races if r["id"] in (town["data"].get("race_ids") or [])] or races
    if not local:
        return "Pip", "local"
    race = rng.choice(local)
    pool = nm.names_by_race(store, rng, [race], 1)
    names = [n for ns in pool.values() for n in ns]
    return (names[0] if names else "Pip"), race["name"]


def view(sheet: dict[str, Any], now: float | None = None) -> dict[str, Any] | None:
    sq = of(sheet)
    if not sq:
        return None
    now = now or time.time()
    e = sq.get("errand")
    return {
        **{k: sq[k] for k in ("id", "name", "people", "from", "errands")},
        "pack": sq["pack"],
        "slots": PACK_SLOTS,
        "errand": dict(e, label=ERRANDS[e["kind"]], seconds_left=max(0, round(e["until"] - now))) if e else None,
        "promote_after": PROMOTE_AFTER,
        "can_promote": ready_to_promote(sheet),
        "wage": WAGE,
    }
