"""Bond cards (rework stage 14): a companion who likes the hero lends a card to the hero's
deck for each fight they share. Friendly (approval 20+) lends an uncommon card, devoted
(60+) a rare one. Below that, nothing: the bond is earned by deeds (``play/approval.py``)."""

from __future__ import annotations

from typing import Any

from app.play.cards import recipes as rcp
from app.play.cards.recipes import R, dmg, draw, grd, heal

FRIENDLY, DEVOTED = 20, 60

BY_ROLE = {
    "martial": R("bond.steps-in", "{name} Steps In", "attack", 1, "foe", [dmg(), draw(1)], tags=("party",)),
    "support": R("bond.steadying-word", "{name}'s Steadying Word", "spell", 1, "all_allies", [heal()], tags=("party",)),
    "caster": R("bond.cover-fire", "{name}'s Cover Fire", "spell", 1, "all_foes", [dmg()], tags=("aoe", "party")),
    "hybrid": R("bond.watches-your-back", "{name} Watches Your Back", "guard", 1, "self", [grd(), draw(1)], tags=("guard", "party")),
}


def tier(approval: int) -> str | None:
    if approval >= DEVOTED:
        return "rare"
    if approval >= FRIENDLY:
        return "uncommon"
    return None


def card_for(companion: dict[str, Any], level: int) -> dict[str, Any] | None:
    rarity = tier(int(companion.get("companion", {}).get("approval", 0)))
    if not rarity:
        return None
    recipe = BY_ROLE.get(companion.get("class_role") or "martial", BY_ROLE["hybrid"])
    card = rcp.build(recipe, level, rarity)
    first = companion["name"].split()[0]
    card["name"] = recipe["name"].format(name=first)
    card["id"] = f"bond:{companion['id']}"
    card["bond"] = companion["id"]
    return card


def cards(companions: list[dict[str, Any]], level: int) -> list[dict[str, Any]]:
    return [c for c in (card_for(x, level) for x in companions) if c]
