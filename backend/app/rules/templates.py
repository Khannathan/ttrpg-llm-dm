"""Tested number templates for generated peoples and classes.

The world model invents a people's culture and a class's flavour; asking it for hit dice,
saving throws and ability bonuses cost tokens and retries and gave uneven results. Instead
it picks a role and the abilities that matter, and these templates supply the numbers.
The output has the same shape as before, so the rules engine reads it unchanged.
"""

from __future__ import annotations

from typing import Any

ABILITIES = ("STR", "DEX", "CON", "INT", "WIS", "CHA")

# role: hit die, armor training, the save every class of the role gets, a second key ability
ROLES: dict[str, dict[str, Any]] = {
    "martial": {"hit_die": 10, "armor": "heavy", "save": "CON", "second": "CON"},
    "skirmisher": {"hit_die": 8, "armor": "light", "save": "DEX", "second": "DEX"},
    "caster": {"hit_die": 6, "armor": "none", "save": "WIS", "second": "CON"},
    "support": {"hit_die": 8, "armor": "medium", "save": "WIS", "second": "CON"},
    "hybrid": {"hit_die": 8, "armor": "medium", "save": "CON", "second": "CON"},
}
# Second save when the role's save is already the key ability.
FALLBACK_SAVE = {"CON": "STR", "DEX": "INT", "WIS": "CHA"}
SPEED = {"tiny": 20, "small": 25, "medium": 30, "large": 35, "huge": 35}


def _ability(value: Any, default: str) -> str:
    v = getattr(value, "value", value)
    return v if v in ABILITIES else default


def apply_class_template(data: dict[str, Any]) -> dict[str, Any]:
    """Fill hit_die, primary_abilities, saving_throws and armor_training from the role."""
    role = getattr(data.get("role"), "value", data.get("role"))
    t = ROLES.get(role, ROLES["hybrid"])
    key = _ability(data.get("key_ability"), "STR")
    if "hit_die" in data and "saving_throws" in data:  # an older world's own numbers
        return data
    save2 = t["save"] if t["save"] != key else FALLBACK_SAVE.get(key, "CON")
    primary = [key] + ([t["second"]] if t["second"] != key else [])
    return {
        **data,
        "role": role or "hybrid",
        "hit_die": t["hit_die"],
        "primary_abilities": primary,
        "saving_throws": [key, save2],
        "armor_training": t["armor"],
    }


def apply_race_template(data: dict[str, Any]) -> dict[str, Any]:
    """Fill ability_bonuses (+2 and +1) and speed from size."""
    if "ability_bonuses" in data:
        return data
    best = _ability(data.get("best_ability"), "CON")
    second = _ability(data.get("second_ability"), "WIS")
    bonuses = [{"ability": best, "bonus": 2}]
    if second != best:
        bonuses.append({"ability": second, "bonus": 1})
    size = getattr(data.get("size"), "value", data.get("size")) or "medium"
    return {**data, "ability_bonuses": bonuses, "speed": SPEED.get(size, 30)}
