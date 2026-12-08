"""Trading between players: a window where two heroes on the same tile each put up items
and gold, both accept, and the swap happens at once.

Changing either side clears both acceptances, so nobody accepts one deal and gets
another. A trade left untouched for ten minutes lapses. Worn gear has to come off first.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from app.rules import items as itm

TRADES = "trades"  # world meta: trade id -> trade
TTL_S = 600


class TradeError(ValueError):
    """Shown to the player as is."""


def _all(store: Any, now: float | None = None) -> dict[str, dict[str, Any]]:
    now = now or time.time()
    return {k: v for k, v in (store.get_world_meta(TRADES) or {}).items() if now - v.get("touched", 0) < TTL_S}


def _save(store: Any, trades: dict[str, dict[str, Any]]) -> None:
    store.set_world_meta(TRADES, trades)


def of(store: Any, hero_id: str) -> dict[str, Any] | None:
    return next((t for t in _all(store).values() if hero_id in (t["a"], t["b"])), None)


def _other(t: dict[str, Any], hero_id: str) -> str:
    return t["b"] if t["a"] == hero_id else t["a"]


def open_trade(store: Any, me: str, other: str) -> dict[str, Any]:
    from app.play import parties

    if me == other:
        raise TradeError("You can't trade with yourself")
    mine, theirs = store.get_character(me), store.get_character(other)
    if not theirs or theirs.get("owner") != "player":
        raise TradeError("Trade with another player's hero")
    if (mine or {}).get("account_id", "") == theirs.get("account_id", ""):
        raise TradeError("Those are both your heroes: use your bank to move things between them")
    if not parties.hex_of(store, me) or parties.hex_of(store, me) != parties.hex_of(store, other):
        raise TradeError(f"{theirs['name']} isn't here")
    for hero in (me, other):
        if (parties._meta(store, "play", parties.adventure_of(store, hero)) or {}).get("mode") == "combat":
            raise TradeError("Not in the middle of a fight")
    if of(store, me):
        raise TradeError("Finish your other trade first")
    if of(store, other):
        raise TradeError(f"{theirs['name']} is trading with someone else")
    trades = _all(store)
    t = {
        "id": uuid.uuid4().hex[:10],
        "a": me,
        "b": other,
        "names": {me: mine["name"], other: theirs["name"]},
        "offer": {me: {"items": [], "gold": 0}, other: {"items": [], "gold": 0}},
        "accepted": {me: False, other: False},
        "touched": time.time(),
    }
    trades[t["id"]] = t
    _save(store, trades)
    return t


def _check_offer(sheet: dict[str, Any], items: list[dict[str, Any]], gold: int) -> list[dict[str, Any]]:
    if gold < 0 or gold > int(sheet.get("gold", 0)):
        raise TradeError("You don't have that much gold")
    inv = {i["id"]: i for i in sheet.get("inventory", [])}
    out = []
    for want in items:
        item = inv.get(want["id"])
        if not item:
            raise TradeError("You don't have that any more")
        if item.get("equipped"):
            raise TradeError(f"Take off {item['name']} first")
        if item.get("bound"):
            raise TradeError(f"{item['name']} is bound to you: it can't be traded")
        qty = int(want.get("qty") or item["qty"])
        if qty < 1 or qty > int(item["qty"]):
            raise TradeError(f"You have {item['qty']} × {item['name']}")
        out.append({"id": item["id"], "qty": qty})
    return out


def offer(store: Any, trade_id: str, me: str, items: list[dict[str, Any]], gold: int) -> dict[str, Any]:
    trades = _all(store)
    t = trades.get(trade_id)
    if not t or me not in (t["a"], t["b"]):
        raise TradeError("That trade is over")
    t["offer"][me] = {"items": _check_offer(store.get_character(me), items, int(gold)), "gold": int(gold)}
    t["accepted"] = {t["a"]: False, t["b"]: False}
    t["touched"] = time.time()
    _save(store, trades)
    return t


def _new_slots(sheet: dict[str, Any], incoming: list[dict[str, Any]]) -> int:
    held = {(i["kind"], i["name"]) for i in sheet.get("inventory", [])}
    return sum(
        1 for i in incoming
        if not (i["kind"] in ("material", "consumable", "gear") and (i["kind"], i["name"]) in held)
    )  # fmt: skip


def accept(store: Any, trade_id: str, me: str) -> dict[str, Any]:
    """Accept the trade as it stands. When both have, the goods change hands. Returns the
    trade, with "done" set once the swap has happened."""
    from app.skills.service import save as save_sheet
    from app.skills.training import free_slots

    trades = _all(store)
    t = trades.get(trade_id)
    if not t or me not in (t["a"], t["b"]):
        raise TradeError("That trade is over")
    t["accepted"][me] = True
    t["touched"] = time.time()
    if not all(t["accepted"].values()):
        _save(store, trades)
        return t
    a, b = store.get_character(t["a"]), store.get_character(t["b"])
    try:
        for sheet in (a, b):
            o = t["offer"][sheet["id"]]
            _check_offer(sheet, o["items"], o["gold"])
    except TradeError as exc:
        t["accepted"] = {t["a"]: False, t["b"]: False}
        _save(store, trades)
        raise TradeError(f"The trade changed: {exc}") from exc
    given: dict[str, list[dict[str, Any]]] = {}
    for sheet in (a, b):
        o = t["offer"][sheet["id"]]
        given[sheet["id"]] = [itm.remove_item(sheet, x["id"], x["qty"]) for x in o["items"]]
        sheet["gold"] = int(sheet.get("gold", 0)) - o["gold"]
    for sheet, other in ((a, b), (b, a)):
        if free_slots(sheet) < _new_slots(sheet, given[other["id"]]):
            t["accepted"] = {t["a"]: False, t["b"]: False}
            _save(store, trades)
            raise TradeError(f"{sheet['name']}'s pack is too full for this")  # the heroes weren't saved
    for sheet, other in ((a, b), (b, a)):
        for item in given[other["id"]]:
            itm.add_item(sheet, {**item, "equipped": False})
        sheet["gold"] += t["offer"][other["id"]]["gold"]
    save_sheet(store, a)
    save_sheet(store, b)
    trades.pop(trade_id, None)
    _save(store, trades)
    t["done"] = True
    t["given"] = {k: [f"{i['qty']} × {i['name']}" if i["qty"] > 1 else i["name"] for i in v] for k, v in given.items()}
    return t


def cancel(store: Any, trade_id: str, me: str) -> dict[str, Any] | None:
    trades = _all(store)
    t = trades.pop(trade_id, None)
    if t and me in (t["a"], t["b"]):
        _save(store, trades)
        return t
    return None


def view(store: Any, t: dict[str, Any] | None, me: str) -> dict[str, Any] | None:
    """The trade as one side sees it: both offers, with each item's details."""
    if not t:
        return None
    other = _other(t, me)

    def side(hero_id: str) -> dict[str, Any]:
        sheet = store.get_character(hero_id) or {}
        inv = {i["id"]: i for i in sheet.get("inventory", [])}
        o = t["offer"][hero_id]
        items = []
        for x in o["items"]:
            i = inv.get(x["id"])
            if i:
                items.append({"id": i["id"], "name": i["name"], "kind": i["kind"], "qty": x["qty"],
                              "rarity": i.get("rarity", "common"), "stats": itm.describe_stats(i), "price": i.get("price", 0)})  # fmt: skip
        return {"hero": hero_id, "name": t["names"][hero_id], "items": items, "gold": o["gold"], "accepted": t["accepted"][hero_id]}

    return {"id": t["id"], "mine": side(me), "theirs": side(other), "expires": t["touched"] + TTL_S}
