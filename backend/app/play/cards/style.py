"""Every fight is a card fight, and every hero and companion counts HP on the card scale.

Worlds made before classic dice fights were retired are moved over the first time they're
played: each character keeps the same share of their health on the larger card scale, and
a classic fight left half-finished is broken off (see ``settle`` and ``session.get_play``).
"""

from __future__ import annotations

from typing import Any

from app.rules.character import CARD_HP_SCALE, hp_scale, set_hp_scale
from app.storage.world_store import WorldStore

SETTLED = "cards_only"  # world meta: this world's characters are all on the card scale


def _save(store: WorldStore, sheet: dict[str, Any]) -> None:
    data = {k: v for k, v in sheet.items() if k not in ("id", "owner", "name", "created_at")}
    store.put_character(sheet["name"], data, owner=sheet["owner"], character_id=sheet["id"])


def fit(store: WorldStore, sheet: dict[str, Any]) -> bool:
    """Put one sheet on the card HP scale and record its deck (in place; not saved).
    True if its HP changed."""
    from app.play.cards import decks

    decks.record(sheet)
    return set_hp_scale(sheet, CARD_HP_SCALE)


def apply(store: WorldStore) -> int:
    """Move every character in the world onto the card scale. Returns how many changed."""
    changed = 0
    for sheet in store.list_characters():
        if hp_scale(sheet) != CARD_HP_SCALE and fit(store, sheet):
            _save(store, sheet)
            changed += 1
    return changed


def settle(store: WorldStore) -> None:
    """Once per world: move a world from before the change onto the card scale, and drop
    its old Fights setting."""
    if store.get_meta(SETTLED):
        return
    apply(store)
    settings = store.get_meta("settings")
    if isinstance(settings, dict) and "combat" in settings:
        store.set_meta("settings", {k: v for k, v in settings.items() if k != "combat"})
    store.set_meta(SETTLED, True)
