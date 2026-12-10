"""Shops: what a settlement sells, at what price, and trading with it.

Stock is set by code from the settlement's size (a hamlet sells rope and spears, a city
sells plate), restocks every week of game time, and buys your gear at half price. In
bigger towns the DM model can write a few unusual wares with names and stories; their
numbers still come from the item rules.

Standing matters here too: a town that trusts you brings out its better wares (one
uncommon piece from "friendly"-plus, a rare one once you're revered), and once a day you
can haggle: a Persuasion roll, helped by how much they like you, for a better price, or a
worse one if it goes badly.
"""

from __future__ import annotations

from app.play import lands, market

import random
from typing import Any

from app.llm.structured import LLMService
from app.play import renown as ren
from app.play import reputation as rep_
from app.play import world as wld
from app.play.dm import ShopSpecials, system_prompt
from app.rules.items import BASES, add_item, make_item, remove_item, sell_price
from app.storage.world_store import WorldStore

RESTOCK_DAYS = 7
TIER = {"hamlet": 1, "outpost": 1, "village": 2, "town": 3, "fortress": 3, "city": 4}
STOCK: dict[int, list[tuple[str, int]]] = {
    1: [("dagger", 2), ("spear", 2), ("quarterstaff", 1), ("padded", 1), ("leather", 1),
        ("healing_potion", 2), ("rations", 20), ("rope", 3), ("torch", 10)],
    2: [("mace", 1), ("shortsword", 2), ("shortbow", 1), ("hide", 1), ("shield", 2),
        ("healing_potion", 1), ("tools", 1), ("cloak", 1)],
    3: [("longsword", 2), ("rapier", 1), ("warhammer", 1), ("crossbow", 1), ("greataxe", 1),
        ("studded_leather", 1), ("chain_shirt", 1), ("scale_mail", 1), ("chain_mail", 1),
        ("greater_healing_potion", 1), ("ring", 1), ("earring", 1), ("amulet", 1), ("belt", 1)],
    4: [("greatsword", 1), ("longbow", 1), ("plate", 1), ("greater_healing_potion", 2), ("healing_potion", 3)],
}  # fmt: skip
SHOP_WORDS = (
    "market",
    "smith",
    "shop",
    "store",
    "trader",
    "bazaar",
    "emporium",
    "forge",
    "outfitter",
    "merchant",
)
MERCHANT_WORDS = (
    "merchant",
    "trader",
    "smith",
    "shopkeep",
    "peddler",
    "vendor",
    "quartermaster",
    "innkeep",
)


FAVOURED_GEAR = ("longsword", "rapier", "shortbow", "longbow", "chain_shirt", "studded_leather", "shield", "warhammer")
HAGGLE_DC = 15
HAGGLE_WIN = 0.9  # x price for the rest of the day
HAGGLE_GREAT = 0.85  # on a natural 20, or beating the DC by 10
HAGGLE_LOSE = 1.05


class ShopError(ValueError):
    pass


def settlement_here(store: WorldStore) -> dict[str, Any] | None:
    here = (store.get_meta("party") or {}).get("hex")
    if not here:
        return None
    return next(
        (e for e in store.list_entities("settlement") if e["data"].get("hex") == here),
        None,
    )


def _stock(settlement: dict[str, Any], day: int) -> list[dict[str, Any]]:
    tier = TIER.get(settlement["data"].get("kind", "village"), 2)
    rng = random.Random(f"{settlement['id']}:{day // RESTOCK_DAYS}")
    items = []
    for t in range(1, tier + 1):
        for base, qty in STOCK[t]:
            if (
                BASES[base]["kind"] in ("weapon", "armor", "shield", "cape", "ring", "earring", "amulet", "belt")
                and rng.random() < 0.15
            ):
                continue  # sold out this week
            items.append(make_item(base, qty=qty, source="shop"))
    return items


def _favoured(settlement: dict[str, Any], day: int) -> list[dict[str, Any]]:
    """Wares kept under the counter for people the town trusts."""
    rng = random.Random(f"{settlement['id']}:{day // RESTOCK_DAYS}:favoured")
    picks = rng.sample([b for b in FAVOURED_GEAR if b in BASES], 2)
    out = []
    for base, (rarity, need) in zip(picks, (("uncommon", rep_.FAVOURED_AT), ("uncommon", 60))):
        item = make_item(base, rarity=rarity, source="favoured")
        item["min_affinity"] = need
        out.append(item)
    return out


def _wares(store: WorldStore, shop: dict[str, Any]) -> list[dict[str, Any]]:
    """What the player is shown: the shelves, plus the back room if the town likes them."""
    affinity = rep_.town_standing(store, settlement_here(store))
    extra = [i for i in shop.get("favoured", []) if affinity >= i.get("min_affinity", 999)]
    items = shop["items"]
    if wld.thin_stock(store, settlement_here(store)):  # plague or siege: half the shelves are bare
        items = [i for n, i in enumerate(items) if n % 2 == 0]
    return extra + items


def get_shop(store: WorldStore) -> dict[str, Any]:
    settlement = settlement_here(store)
    if not settlement:
        raise ShopError("There's no shop out here. Travel to a settlement to trade.")
    if wld.is_ruined(store, settlement):
        raise ShopError(f"Nothing is left of the market in {settlement['name']}.")
    if rep_.town_standing(store, settlement) <= rep_.REFUSE_TRADE_AT:
        raise ShopError(
            f"The traders of {settlement['name']} won't deal with you. Your name is mud here."
        )
    day = int((store.get_meta("clock") or {}).get("day", 1))
    key = f"shop:{settlement['id']}"
    shop = store.get_meta(key)
    if not shop or day - int(shop["stocked_day"]) >= RESTOCK_DAYS:
        d = settlement["data"]
        places = [
            p
            for p in d.get("notable_places", [])
            if any(w in p.lower() for w in SHOP_WORDS)
        ]
        keeper = next(
            (
                n
                for n in store.list_entities("npc")
                if n["data"].get("settlement_id") == settlement["id"]
                and any(
                    w in n["data"].get("occupation", "").lower() for w in MERCHANT_WORDS
                )
            ),
            None,
        )
        shop = {
            "settlement_id": settlement["id"],
            "name": places[0] if places else f"The {settlement['name']} market",
            "keeper": keeper["name"] if keeper else None,
            "tier": TIER.get(d.get("kind", "village"), 2),
            "stocked_day": day,
            "items": _stock(settlement, day),
            "favoured": _favoured(settlement, day),
            "specials_written": False,
        }
        store.set_meta(key, shop)
    return shop


def _save(store: WorldStore, shop: dict[str, Any]) -> None:
    store.set_meta(f"shop:{shop['settlement_id']}", shop)


def _terms(store: WorldStore, character: dict[str, Any] | None = None) -> dict[str, Any]:
    """Price multipliers from how the town sees you: friends pay less and get more, and the
    hero's renown favours in this region (``play.renown``) take a little more off."""
    settlement = settlement_here(store)
    affinity = rep_.town_standing(store, settlement)
    times = wld.price_factor(store, settlement)  # festivals, plague, siege, war
    factor = rep_.price_factor(affinity)
    day = int((store.get_meta("clock") or {}).get("day", 1))
    haggle = (store.get_meta(f"shop:{settlement['id']}") or {}).get("haggle") or {}
    deal = float(haggle.get("factor", 1.0)) if haggle.get("day") == day else 1.0
    region_id = settlement["data"].get("region_id")
    bargain = ren.factor(character, region_id, "bargain")
    trade = ren.factor(character, region_id, "trade")
    return {
        "affinity": affinity,
        "tier": rep_.tier(affinity),
        "buy": round(factor * deal * times * (1 - bargain), 3),
        "sell": round((2 - factor) / deal * (1 + trade), 3),
        "renown": {"bargain": bargain, "trade": trade},
        "times": times,
        "conditions": [wld.EFFECTS[e["kind"]]["label"] for e in wld.town_effects(store, settlement)],
        "haggled": haggle.get("day") == day,
        "deal": deal,
        "market": market.factors(store, settlement),
        "tax": lands.tax(lands.ruler_of(store, settlement["data"].get("region_id"))),
    }


def _buy_price(item: dict[str, Any], terms: dict[str, Any]) -> int:
    return max(1, round(item["price"] * terms["buy"] * _local(item, terms) * (1 + float(terms.get("tax") or 0))))


def _sell_price(item: dict[str, Any], terms: dict[str, Any]) -> int:
    return round(sell_price(item) * terms["sell"] * _local(item, terms))


def _local(item: dict[str, Any], terms: dict[str, Any]) -> float:
    """Supply and demand here (app/play/market.py): made here is cheap, scarce is dear."""
    good = market.good_of(item)
    return float((terms.get("market") or {}).get(good, 1.0)) if good else 1.0


def view(store: WorldStore, character: dict[str, Any]) -> dict[str, Any]:
    shop = get_shop(store)
    terms = _terms(store, character)
    return {
        **shop,
        "items": [
            dict(i, base_price=i["price"], price=_buy_price(i, terms))
            for i in _wares(store, shop)
        ],
        "settlement": settlement_here(store)["name"],
        "can_write_specials": shop["tier"] >= 3 and not shop["specials_written"],
        "sell_prices": {
            i["id"]: _sell_price(i, terms) for i in character.get("inventory", [])
        },
        "terms": terms,
        "goods": market.summary(store, settlement_here(store)),
        "coin": market.coin(store),
    }


def buy(
    store: WorldStore, character: dict[str, Any], item_id: str, qty: int = 1
) -> dict[str, Any]:
    shop = get_shop(store)
    ware = next((i for i in _wares(store, shop) if i["id"] == item_id), None)
    if ware is None:
        raise ShopError("That's no longer for sale")
    shelf = shop["items"] if ware in shop["items"] else shop["favoured"]
    qty = max(1, min(qty, ware["qty"]))
    cost = _buy_price(ware, _terms(store, character)) * qty
    if cost > int(character.get("gold", 0)):
        raise ShopError(f"That costs {cost} gold; you have {character.get('gold', 0)}")
    character["gold"] = int(character["gold"]) - cost
    bought = dict(ware, qty=qty, source="bought")
    bought.pop("min_affinity", None)
    if qty >= ware["qty"]:
        shelf.remove(ware)
    else:
        ware["qty"] -= qty
        bought["id"] = make_item(ware["base"])["id"]
    add_item(character, bought)
    _save(store, shop)
    return {"item": bought, "cost": cost}


def sell(
    store: WorldStore, character: dict[str, Any], item_id: str, qty: int = 1
) -> dict[str, Any]:
    shop = get_shop(store)
    item = next((i for i in character.get("inventory", []) if i["id"] == item_id), None)
    if item is None:
        raise ShopError("You don't have that")
    sold = remove_item(character, item_id, qty)
    earned = _sell_price(sold, _terms(store, character)) * sold["qty"]
    character["gold"] = int(character.get("gold", 0)) + earned
    shop["items"].append(dict(sold, equipped=False, source="shop"))
    _save(store, shop)
    return {"item": sold, "earned": earned}


async def write_specials(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    """Ask the DM model for a few named, storied wares; the code sets their numbers."""
    shop = get_shop(store)
    if shop["tier"] < 3:
        raise ShopError("This place is too small for anything unusual")
    if shop["specials_written"]:
        raise ShopError("You've already seen this week's special wares")
    settlement = settlement_here(store)
    gear = [b for b, v in BASES.items() if v["kind"] in ("weapon", "armor", "shield")]
    messages = [
        {"role": "system", "content": system_prompt(store)},
        {
            "role": "user",
            "content": (
                f"SHOP: {shop['name']} in {settlement['name']}. {settlement['data'].get('description', '')[:600]}\n\n"
                "TASK: The shopkeeper shows the player 2 or 3 unusual, finely made pieces of gear (weapons, armor "
                "or shields) that fit this place and this world. Give each a name, the closest kind from the list, "
                f"and a short history. Kinds: {', '.join(gear)}."
            ),
        },
    ]
    result = await llm.generate_json("dm", ShopSpecials, messages)
    rng = random.Random(f"{shop['settlement_id']}:{shop['stocked_day']}:specials")
    added = []
    for found in result.items[:3]:
        base = found.base.value
        if BASES[base]["kind"] not in ("weapon", "armor", "shield"):
            base = rng.choice(gear)
        rarity = "uncommon"  # shops sell common and uncommon; rarer gear drops or is made
        item = make_item(
            base, found.name, rarity, found.description, source="shop special"
        )
        shop["items"].insert(0, item)
        added.append(item)
    shop["specials_written"] = True
    _save(store, shop)
    return {"added": added}


def haggle(store: WorldStore, character: dict[str, Any], roll: Any) -> dict[str, Any]:
    """Settle a haggle the code already rolled: a better or worse price for the rest of the day."""
    shop = get_shop(store)
    day = int((store.get_meta("clock") or {}).get("day", 1))
    if (shop.get("haggle") or {}).get("day") == day:
        raise ShopError("You've already haggled here today")
    natural = roll.kept[0]
    won = roll.total >= HAGGLE_DC
    factor = (
        HAGGLE_GREAT
        if won and (natural == 20 or roll.total >= HAGGLE_DC + 10)
        else HAGGLE_WIN
        if won
        else HAGGLE_LOSE
    )
    shop["haggle"] = {"day": day, "factor": factor}
    _save(store, shop)
    return {"success": won, "factor": factor, "natural": natural}


def haggle_bonus(store: WorldStore, character: dict[str, Any]) -> int:
    """Persuasion, plus a nudge from how the town feels about you (-5 to +5)."""
    affinity = rep_.town_standing(store, settlement_here(store))
    return int(character.get("skills", {}).get("Persuasion", 0)) + max(-5, min(5, affinity // 20))
