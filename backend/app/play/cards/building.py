"""Deck building between fights (card combat stage 5).

Where a hero may change their deck, and what it costs:

* **Choosing cards** (leave some out, put them back): in a town, or at camp (the day of the
  party's long rest). The active deck keeps between MIN_DECK and MAX_DECK cards.
* **Camp upgrade**: at camp, one card a day is upgraded (+) for free.
* **Trainers** (towns and cities with a craft guild): upgrade a card, or remove one for good,
  for gold. Prices grow with level, a new sink for the economy.

How heroes *gain* cards (picks after fights, quests, level-ups, loot) is still open and
comes with the cards-and-balance pass; nothing here adds a card.

Everything is stored on ``sheet["deck"]`` by the cards' stable ids (``decks.given``):
``left_out``, ``upgraded``, ``removed`` and ``camp_day`` (the last day a free camp upgrade
was used).
"""

from __future__ import annotations

from typing import Any

from app.play.cards import catalog as cat
from app.play.cards import decks
from app.rules import levels as lv

UPGRADE_BASE, UPGRADE_PER_LEVEL = 20, 10
REMOVE_BASE, REMOVE_PER_LEVEL = 30, 15


class DeckError(ValueError):
    """A deck change that isn't allowed (the message says why)."""


def upgrade_price(level: int) -> int:
    return UPGRADE_BASE + UPGRADE_PER_LEVEL * lv.rank(level)


def remove_price(level: int) -> int:
    return REMOVE_BASE + REMOVE_PER_LEVEL * lv.rank(level)


def places(town: dict[str, Any] | None, trainer: bool, camp: bool, fighting: bool) -> dict[str, Any]:
    """What the hero can do with their deck right here and now."""
    town_ok = bool(town) and not fighting
    camp_ok = camp and not fighting
    return {
        "edit": town_ok or camp_ok,
        "camp": camp_ok,
        "trainer": town_ok and trainer,
        "town": town["name"] if town else None,
        "why": (
            "Not during a fight"
            if fighting
            else ""
            if town_ok or camp_ok
            else "Change your deck in a town, or at camp after a long rest"
        ),
    }


def _card(sheet: dict[str, Any], card_id: str) -> dict[str, Any]:
    for c in decks.collection(sheet):
        if c.get("id") == card_id:
            return c
    raise DeckError("That card isn't in your collection")


def set_left_out(sheet: dict[str, Any], ids: list[str]) -> None:
    """Choose which cards stay out of the active deck."""
    rec = decks.record(sheet)
    have = {c["id"] for c in decks.collection(sheet)}
    ids = list(dict.fromkeys(i for i in ids if i in have))
    active = len(have) - len(ids)
    if active < decks.MIN_DECK:
        raise DeckError(f"A deck needs at least {decks.MIN_DECK} cards")
    if active > decks.MAX_DECK:
        raise DeckError(f"A deck holds at most {decks.MAX_DECK} cards: leave {active - decks.MAX_DECK} more out")
    rec["left_out"] = ids


def upgrade(sheet: dict[str, Any], card_id: str) -> dict[str, Any]:
    """Upgrade one card (+). Returns the upgraded card."""
    c = _card(sheet, card_id)
    if c.get("upgraded"):
        raise DeckError(f"{c['name']} is already upgraded")
    if c.get("type") == "junk":
        raise DeckError("That card can't be upgraded")
    rec = decks.record(sheet)
    rec.setdefault("upgraded", []).append(card_id)
    return cat.upgrade(c)


def remove(sheet: dict[str, Any], card_id: str) -> dict[str, Any]:
    """Take a card out of the collection for good (it won't come back with the same gear)."""
    c = _card(sheet, card_id)
    rec = decks.record(sheet)
    if len(decks.collection(sheet)) - 1 < decks.MIN_DECK:
        raise DeckError(f"A deck needs at least {decks.MIN_DECK} cards")
    rec.setdefault("removed", []).append(card_id)
    rec["left_out"] = [i for i in rec.get("left_out", []) if i != card_id]
    rec["upgraded"] = [i for i in rec.get("upgraded", []) if i != card_id]
    return c


def camp_upgrade_used(sheet: dict[str, Any], day: int) -> bool:
    return (sheet.get("deck") or {}).get("camp_day") == day


def camp_upgrade(sheet: dict[str, Any], card_id: str, day: int) -> dict[str, Any]:
    if camp_upgrade_used(sheet, day):
        raise DeckError("You've used today's camp upgrade; the next comes with tomorrow's rest")
    out = upgrade(sheet, card_id)
    decks.record(sheet)["camp_day"] = day
    return out
