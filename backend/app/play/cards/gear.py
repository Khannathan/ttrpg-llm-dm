"""Capes, rings and amulets in card fights: a card or two each, and one passive.

A passive works by itself in every card fight: Ward or Might at the start, extra Guard or
an extra card on the first round. Rarer trinkets give bigger numbers (``rarity_factor``),
a cape from rare up gives a second card, and unique capes are hand-made: two passives and
cards of their own (``UNIQUE_CAPES``, kept by ``item["signature"]``). No model call.

Weapons, armor and shields give passives only when unique (their signature).
"""

from __future__ import annotations

from typing import Any

from app.play.cards import catalog as cat

PASSIVES: dict[str, str] = {
    "ward_start": "Start each fight with {n} Ward.",
    "might_start": "Start each fight with {n} Might.",
    "guard_first": "{n} extra Guard on the first round.",
    "draw_first": "Draw {n} extra card{s} on the first round.",
}
CAPE_PASSIVES = ("ward_start", "draw_first", "guard_first", "might_start")
RING_PASSIVES = ("might_start", "draw_first")
AMULET_PASSIVES = ("ward_start", "guard_first")
SIGNATURE_PASSIVES = ("might_start", "ward_start")  # unique weapons and armor


# Unique capes: written by hand for now (Aaron plans to revisit capes). Each has two
# passives and its own cards; ``make_unique_cape`` turns one into an item.
UNIQUE_CAPES: dict[str, dict[str, Any]] = {
    "ember-mantle": {
        "name": "The Ember Mantle",
        "base": "mantle",
        "description": "Its hem never stops smouldering.",
        "passives": [("might_start", 2), ("ward_start", 1.0)],
        "cards": [("Ember Veil", "ward_burn")],
    },
    "long-night": {
        "name": "Cloak of the Long Night",
        "base": "cloak",
        "description": "Light slides off it like rain.",
        "passives": [("draw_first", 2), ("guard_first", 1.0)],
        "cards": [("Nightfall", "blind_row")],
    },
    "wayfarer": {
        "name": "The Wayfarer's Last Coat",
        "base": "cloak",
        "description": "Patched by a hundred roads and none of them gave in.",
        "passives": [("ward_start", 1.5), ("draw_first", 1)],
        "cards": [("Second Wind of the Road", "mend_keep")],
    },
}


def make_unique_cape(key: str, level: int = 1) -> dict[str, Any]:
    from app.rules.items import make_item

    u = UNIQUE_CAPES[key]
    item = make_item(u["base"], u["name"], "unique", u["description"], source="unique", level=level)
    item["signature"] = key
    return item


def _b(level: int, item: dict[str, Any] | None, share: float = 1.0) -> float:
    return cat.budget(1, level) * cat.rarity_factor(item) * share


def _signature_card(name: str, shape: str, item: dict[str, Any], level: int) -> dict[str, Any]:
    b = _b(level, item)
    src = item.get("id", "")
    key = f"cape:{item.get('signature')}:{shape}"
    if shape == "ward_burn":
        return cat.card(key, name, "spell", 1, "self", [
            {"do": "ward", "amount": cat._amount(b * 0.6, cat.PRICE["ward"])},
            {"do": "might", "amount": 1},
        ], source=src)
    if shape == "blind_row":
        return cat.card(key, name, "spell", 1, "row", [
            {"do": "status", "status": "blinded", "stacks": 2},
        ], source=src)
    return cat.card(key, name, "spell", 1, "self", [
        {"do": "heal", "amount": cat._amount(b * 0.8, cat.PRICE["heal"])},
    ], ["keep"], source=src)


def trinket_cards(item: dict[str, Any], level: int = 1) -> list[dict[str, Any]]:
    """The cards a cape (1-2), ring (1) or amulet (1) gives."""
    kind, src = item["kind"], item.get("id", "")
    name = item["name"]
    if kind == "cape" and item.get("signature") in UNIQUE_CAPES:
        u = UNIQUE_CAPES[item["signature"]]
        out = [_signature_card(n, shape, item, level) for n, shape in u["cards"]]
        out.append(cat.card(f"cape:{item['signature']}:swirl", f"{name}: Swirl", "guard", 0, "self", [
            {"do": "guard", "amount": cat._amount(_b(level, item, 0.5), cat.PRICE["guard"])},
            {"do": "draw", "n": 1},
        ], source=src))
        for c in out:
            c["rarity"] = "unique"
        return out
    if kind == "cape":
        wrap = cat.card("cape:wrap", f"{name}: Wrap", "guard", 1, "self", [
            {"do": "ward", "amount": cat._amount(_b(level, item), cat.PRICE["ward"])},
        ], source=src)
        out = [cat.with_affixes(wrap, item)]
        if cat.rarity_rank(item) >= 2:  # rare and up: a second card
            out.append(cat.card("cape:swirl", f"{name}: Swirl", "guard", 0, "self", [
                {"do": "guard", "amount": cat._amount(_b(level, item, 0.25), cat.PRICE["guard"])},
                {"do": "draw", "n": 1},
            ], source=src))
            out[-1]["rarity"] = item.get("rarity", "common")
        return out
    if kind == "ring":
        spark = cat.card("ring:spark", f"{name}: Spark", "spell", 1, "foe", [
            {"do": "damage", "amount": cat._amount(_b(level, item, 0.75))},
            {"do": "status", "status": "burning", "stacks": 1},
        ], ["reach"], source=src)
        return [cat.with_affixes(spark, item)]
    if kind == "amulet":
        mend = cat.card("amulet:mend", f"{name}: Mend", "spell", 1, "self", [
            {"do": "heal", "amount": cat._amount(_b(level, item), cat.PRICE["heal"])},
        ], source=src)
        return [cat.with_affixes(mend, item)]
    return []


def _amount(kind: str, level: int, item: dict[str, Any], share: float = 1.0) -> int:
    """How big a passive is: Ward and Guard are about one card's worth; Might and draws are
    small counts that grow at epic and unique."""
    rank = cat.rarity_rank(item)
    if kind == "ward_start":
        return cat._amount(_b(level, item, share), cat.PRICE["ward"])
    if kind == "guard_first":
        return cat._amount(_b(level, item, share), cat.PRICE["guard"])
    base = int(share) if share >= 1 else 1
    return max(base, 1 + (1 if rank >= 3 else 0)) if kind == "might_start" else max(base, 1 + (1 if rank >= 5 else 0))


def passives_of(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """Every passive the hero's worn gear gives: [{kind, n, source}]."""
    from app.rules.items import offhand

    level = int(sheet.get("level", 1))
    out: list[dict[str, Any]] = []
    worn = [i for i in sheet.get("inventory") or [] if i.get("equipped")]
    for item in worn:
        kind = item["kind"]
        if kind == "cape" and item.get("signature") in UNIQUE_CAPES:
            for p, share in UNIQUE_CAPES[item["signature"]]["passives"]:
                out.append({"kind": p, "n": _amount(p, level, item, share), "source": item["name"]})
            continue
        options = {"cape": CAPE_PASSIVES, "ring": RING_PASSIVES, "amulet": AMULET_PASSIVES}.get(kind)
        if options is None:
            if cat.rarity_rank(item) < 5 or (kind == "weapon" and item is offhand(worn)):
                continue
            options = SIGNATURE_PASSIVES  # unique weapons, armor and shields
        p = cat._pick(item, options, 1)[0]
        out.append({"kind": p, "n": _amount(p, level, item), "source": item["name"]})
    return out


def passive_text(p: dict[str, Any]) -> str:
    n = int(p["n"])
    return PASSIVES[p["kind"]].format(n=n, s="" if n == 1 else "s")


def passive_value(p: dict[str, Any], level: int = 1) -> float:
    """What a passive is worth on the card curve (about one card's value at most)."""
    n = int(p["n"])
    kind = p["kind"]
    if kind == "ward_start":
        return n * cat.PRICE["ward"]
    if kind == "guard_first":
        return n * cat.PRICE["guard"]
    if kind == "might_start":
        return n * cat.PRICE["might"]
    return n * cat.PRICE["draw"] * cat.power(level)
