"""Banks: one vault per player in each world, reached from any settlement, shared by all
of that player's heroes there."""

from __future__ import annotations

import uuid
from typing import Any

from app.rules import items as itm
from app.skills.training import SkillError, free_slots

BANKS = "banks"  # world meta: account id -> list of items
STACKS = ("material", "consumable", "gear")


def contents(store: Any, account_id: str) -> list[dict[str, Any]]:
    return list((store.get_world_meta(BANKS) or {}).get(account_id, []))


def _save(store: Any, account_id: str, items: list[dict[str, Any]]) -> None:
    banks = dict(store.get_world_meta(BANKS) or {})
    banks[account_id] = items
    store.set_world_meta(BANKS, banks)


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a["kind"] in STACKS and a["kind"] == b["kind"] and a["name"] == b["name"] and a.get("rarity") == b.get("rarity") and not a.get("description")


def deposit(store: Any, account_id: str, sheet: dict[str, Any], item_id: str, qty: int | None = None) -> dict[str, Any]:
    item = next((i for i in sheet.get("inventory", []) if i["id"] == item_id), None)
    if not item:
        raise SkillError("You don't have that")
    if item.get("equipped"):
        raise SkillError("Take it off first")
    taken = itm.remove_item(sheet, item_id, qty or item["qty"])
    vault = contents(store, account_id)
    same = next((v for v in vault if _same(v, taken)), None)
    if same:
        same["qty"] += taken["qty"]
    else:
        vault.append({**taken, "equipped": False})
    _save(store, account_id, vault)
    return taken


def withdraw(store: Any, account_id: str, sheet: dict[str, Any], item_id: str, qty: int | None = None) -> dict[str, Any]:
    vault = contents(store, account_id)
    item = next((v for v in vault if v["id"] == item_id), None)
    if not item:
        raise SkillError("That isn't in your bank")
    n = max(1, min(int(qty or item["qty"]), item["qty"]))
    stacks = any(i["kind"] == item["kind"] and i["name"] == item["name"] for i in sheet.get("inventory", [])) and item["kind"] in STACKS
    if not stacks and free_slots(sheet) < 1:
        raise SkillError("Your pack is full")
    if n >= item["qty"]:
        vault.remove(item)
        out = item
    else:
        item["qty"] -= n
        out = {**item, "qty": n, "id": uuid.uuid4().hex[:10]}
    _save(store, account_id, vault)
    return itm.add_item(sheet, out)
