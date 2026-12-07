"""Which kind of fight a world uses (its "combat" setting: classic or cards), and keeping
every hero and companion on the matching HP scale.

Switching a world to cards moves every character onto the card HP scale (same share of
health); switching back moves them back. A fight already under way finishes the way it
started; the setting decides the next one.
"""

from __future__ import annotations

from typing import Any

from app.rules.character import CARD_HP_SCALE, hp_scale, set_hp_scale
from app.storage.world_store import WorldStore

STYLES = ("classic", "cards")


def combat_style(store: WorldStore) -> str:
    style = (store.get_meta("settings") or {}).get("combat") or "classic"
    return style if style in STYLES else "classic"


def scale_for(store: WorldStore) -> int:
    return CARD_HP_SCALE if combat_style(store) == "cards" else 1


def _save(store: WorldStore, sheet: dict[str, Any]) -> None:
    data = {k: v for k, v in sheet.items() if k not in ("id", "owner", "name", "created_at")}
    store.put_character(sheet["name"], data, owner=sheet["owner"], character_id=sheet["id"])


def fit(store: WorldStore, sheet: dict[str, Any]) -> bool:
    """Put one sheet on this world's HP scale (in place; not saved). True if it changed."""
    from app.play.cards import decks

    if combat_style(store) == "cards":
        decks.record(sheet)
    return set_hp_scale(sheet, scale_for(store))


def apply(store: WorldStore) -> int:
    """Move every character in the world onto its HP scale. Returns how many changed."""
    changed = 0
    for sheet in store.list_characters():
        if hp_scale(sheet) != scale_for(store) and fit(store, sheet):
            _save(store, sheet)
            changed += 1
    return changed
