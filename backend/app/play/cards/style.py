"""Every fight is a card fight, and every hero and companion counts HP on the card scale."""

from __future__ import annotations

from typing import Any

from app.rules.character import CARD_HP_SCALE, set_hp_scale
from app.storage.world_store import WorldStore

def fit(store: WorldStore, sheet: dict[str, Any]) -> bool:
    """Put one sheet on the card HP scale and record its deck (in place; not saved).
    True if its HP changed."""
    from app.play.cards import decks

    decks.record(sheet)
    return set_hp_scale(sheet, CARD_HP_SCALE)
