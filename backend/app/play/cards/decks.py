"""A hero's deck from their character sheet: weapon, armor and shield, role card, and the
class (and subclass) abilities they know. No model call: every name already exists.

Card fights use four times the sheet's HP (``HP_SCALE``) until the stage that moves every
character to the new scale; then the factor becomes 1.
"""

from __future__ import annotations

from typing import Any

from app.play.cards import catalog as cat
from app.play.cards import engine as eng
from app.rules import abilities as abl
from app.rules.items import equipped

HP_SCALE = 4
BACK_ROW_ROLES = ("caster", "support")


def key_mod(sheet: dict[str, Any]) -> int:
    """The modifier that strengthens a hero's cards: their class's key ability, at most +3."""
    abil = sheet.get("abilities") or {}
    ability = abl.cast_ability(sheet)
    if (sheet.get("class_role") or "martial") in ("martial", "skirmisher", "hybrid"):
        ability = max(("STR", "DEX"), key=lambda a: abil.get(a, {}).get("mod", 0))
    return max(0, min(3, int(abil.get(ability, {}).get("mod", 0))))


def defense_factor(sheet: dict[str, Any]) -> float:
    """How much this hero's Guard and healing must be scaled to match their HP (see
    ``catalog.scale_defense``): the curve assumes BASE_HERO_HP growing like card power."""
    from app.play.cards.foes import BASE_HERO_HP

    level = int(sheet.get("level", 1))
    return (int(sheet["max_hp"]) * HP_SCALE) / (BASE_HERO_HP * cat.power(level))


def build_deck(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    inv = sheet.get("inventory") or []
    level = int(sheet.get("level", 1))
    factor = defense_factor(sheet)
    deck = cat.starter_deck(
        sheet.get("class_role") or "martial",
        weapon=equipped(inv, "weapon"),
        armor=equipped(inv, "armor"),
        shield=equipped(inv, "shield"),
        abilities=[
            p for p in sheet.get("powers") or [] if p.get("effect") != "utility"
        ],
        level=level,
        mod=key_mod(sheet),
    )
    return [cat.scale_defense(c, factor) for c in deck]


def belt(sheet: dict[str, Any], size: int = 3) -> list[dict[str, Any]]:
    """Up to three healing items, the best first, healing their average on the card scale."""
    from app.rules.items import average

    items = [
        i
        for i in sheet.get("inventory") or []
        if i.get("kind") == "consumable" and i.get("heal")
    ]
    out: list[dict[str, Any]] = []
    for i in sorted(items, key=lambda i: -average(i["heal"])):
        for _ in range(int(i.get("qty", 1))):
            if len(out) < size:
                out.append(
                    {
                        "item_id": i["id"],
                        "name": i["name"],
                        "heal": round(average(i["heal"]) * HP_SCALE),
                    }
                )
    return out


def fighter(
    sheet: dict[str, Any], uid: str = "pc", controlled: str = "player"
) -> dict[str, Any]:
    """A party fighter for a card fight, from a character sheet."""
    role = sheet.get("class_role") or "martial"
    return eng.hero(
        sheet["name"],
        int(sheet["hp"]) * HP_SCALE,
        int(sheet["max_hp"]) * HP_SCALE,
        build_deck(sheet),
        uid=uid,
        row="back" if role in BACK_ROW_ROLES else "front",
        controlled=controlled,
        character_id=sheet.get("id"),
        role=role,
        level=int(sheet.get("level", 1)),
        resources=sheet.get("resources") or {},
        belt=belt(sheet),
    )
