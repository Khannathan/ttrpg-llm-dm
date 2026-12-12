"""Card rewards: pick one of three.

After a region boss or a world boss falls, when a quest is done, and at a guild trainer (for
gold), a hero is offered three cards to choose from (or none). Most come from their deck
gimmick's own cards (their class's lanes first), the rest from the neutral library; a world
boss's offer is rarer than a region boss's. The chosen card joins the collection for good,
even when the deck is full (30 cards): then it waits among the left-out cards and the deck
screen offers a swap.

Offers wait on the hero sheet (``deck.offers``) until the player picks or passes, so a
reward never gets lost to a closed tab; at most ``MAX_WAITING`` wait at once (the oldest
goes).

Every 5 levels a hero may also make a card of their own (``forge``): the player says what
they want, the DM model picks its parts from the block library, and code sets the numbers
on the value curve. The player can ask again as often as they like before keeping one.
"""

from __future__ import annotations

import random
import uuid
from typing import Any

from app.play.cards import alignment as algn
from app.play.cards import catalog as cat
from app.play.cards import decks
from app.play.cards import gimmicks as gm
from app.play.cards import recipes as rcp

CHOICES = 3
MAX_WAITING = 5
FORGE_EVERY = 5  # levels between cards the hero makes

# Rarity odds per source: (common, uncommon, rare, epic).
ODDS: dict[str, tuple[float, float, float, float]] = {
    "quest": (0.55, 0.35, 0.10, 0.0),
    "trainer": (0.45, 0.40, 0.15, 0.0),
    "region_boss": (0.25, 0.45, 0.30, 0.0),
    "world_boss": (0.0, 0.35, 0.50, 0.15),
}
SOURCES = {"quest": "a quest done", "trainer": "a guild trainer", "region_boss": "a region boss", "world_boss": "a world boss"}
GIMMICK_SHARE = 0.67  # of the three, about this many from the hero's gimmick
POOL_SHARE = 0.5  # of those, about this many from a free rein class's own pool (fr_pool.py)


class RewardError(ValueError):
    pass


def trainer_price(level: int) -> int:
    return 40 + 20 * int(level)


def _rarity(rng: random.Random, source: str) -> str:
    odds = ODDS.get(source, ODDS["quest"])
    roll = rng.random()
    for name, p in zip(("common", "uncommon", "rare", "epic"), odds):
        if roll < p:
            return name
        roll -= p
    return "rare"


def _pool(sheet: dict[str, Any], rarity: str, gimmick: bool) -> list[dict[str, Any]]:
    want = {"epic": "rare"}.get(rarity, rarity)  # epic offers are rare recipes made at epic strength
    if gimmick:
        gid = gm.of_sheet(sheet)
        g = gm.get(gid)
        if not g:
            return []
        pool = [r for r in g.recipes if r["rarity"] == want] or list(g.recipes)
        lanes = gm.lanes_of(sheet, gid)
        if lanes:  # the class's lanes come up twice as often
            pool = pool + [r for r in pool if r.get("lane") in lanes]
        return pool
    return [r for r in rcp.NEUTRAL if r["rarity"] == want] or list(rcp.NEUTRAL)


def class_pool(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """A free rein class's own card drafts (fr_pool.py), when the hero plays its gimmick."""
    klass = sheet.get("class") or {}
    if not klass.get("card_pool") or gm.of_sheet(sheet) != klass.get("gimmick"):
        return []
    return list(klass["card_pool"])


def _pool_card(sheet: dict[str, Any], i: int, draft: dict[str, Any], rarity: str) -> dict[str, Any]:
    from app.play.cards import forge

    c = forge.compose(draft, sheet, rarity, key=f"pool:{i}")
    c["source"] = "reward"
    return c


def _card(sheet: dict[str, Any], recipe: dict[str, Any], rarity: str) -> dict[str, Any]:
    level = int(sheet.get("level", 1))
    c = rcp.build(recipe, level, rarity)
    c["rarity"] = rarity
    c["name"] = gm.card_name(sheet, recipe["key"], c["name"])
    c["source"] = "reward"
    return algn.tag(c)


def offer(sheet: dict[str, Any], source: str, rng: random.Random | None = None) -> dict[str, Any]:
    """Put a new offer of three cards on the sheet and return it."""
    rng = rng or random.Random()
    has_gimmick = bool(gm.get(gm.of_sheet(sheet)))
    cards: list[dict[str, Any]] = []
    keys: set[str] = set()
    own = class_pool(sheet)
    for i in range(CHOICES):
        rarity = _rarity(rng, source)
        from_gimmick = has_gimmick and (i < round(CHOICES * GIMMICK_SHARE))
        if from_gimmick and own and rng.random() < POOL_SHARE:
            want = {"epic": "rare"}.get(rarity, rarity)
            picks = [(j, d) for j, d in enumerate(own) if f"pool:{j}" not in keys]
            picks = [(j, d) for j, d in picks if d.get("rarity") == want] or picks
            if picks:
                j, d = rng.choice(picks)
                keys.add(f"pool:{j}")
                cards.append(_pool_card(sheet, j, d, rarity))
                continue
        pool = [r for r in _pool(sheet, rarity, from_gimmick) if r["key"] not in keys]
        if not pool:
            pool = [r for r in _pool(sheet, rarity, False) if r["key"] not in keys]
        r = rng.choices(pool, weights=[algn.weight(sheet, x) for x in pool])[0]  # alignment leans
        keys.add(r["key"])
        cards.append(_card(sheet, r, rarity))
    rng.shuffle(cards)
    o = {"id": uuid.uuid4().hex[:8], "source": source, "from": SOURCES.get(source, source), "cards": cards}
    rec = decks.record(sheet)
    waiting = rec.setdefault("offers", [])
    waiting.append(o)
    del waiting[:-MAX_WAITING]
    return o


def _find(sheet: dict[str, Any], offer_id: str) -> dict[str, Any]:
    o = next((x for x in decks.record(sheet).get("offers") or [] if x["id"] == offer_id), None)
    if not o:
        raise RewardError("That offer is gone")
    return o


def add_card(sheet: dict[str, Any], card: dict[str, Any], why: str) -> dict[str, Any]:
    """A card joins the collection for good. When the deck is full it waits among the
    left-out cards (the deck screen offers a swap). Returns the card with ``waiting`` set
    when it went to the bench."""
    rec = decks.record(sheet)
    c = {**card, "id": f"earned:{uuid.uuid4().hex[:8]}", "learned_from": why}
    full = len(decks.build_deck(sheet)) >= decks.MAX_DECK
    rec["earned"].append(c)
    if full:
        rec["left_out"].append(c["id"])
    return {**c, "waiting": full}


def take(sheet: dict[str, Any], offer_id: str, index: int | None) -> dict[str, Any] | None:
    """Keep one card of an offer (``index``), or pass on all of them (None)."""
    o = _find(sheet, offer_id)
    rec = decks.record(sheet)
    rec["offers"] = [x for x in rec["offers"] if x["id"] != offer_id]
    if index is None:
        return None
    if not 0 <= int(index) < len(o["cards"]):
        raise RewardError("Pick one of the three")
    return add_card(sheet, o["cards"][int(index)], f"a reward from {o['from']}")


def swap(sheet: dict[str, Any], card_in: str, card_out: str) -> None:
    """Bring a benched card into a full deck in place of another."""
    rec = decks.record(sheet)
    left = set(rec["left_out"])
    if card_in not in left:
        raise RewardError("That card is already in your deck")
    ids = {c["id"] for c in decks.build_deck(sheet)}
    if card_out not in ids:
        raise RewardError("That card isn't in your deck")
    rec["left_out"] = [x for x in rec["left_out"] if x != card_in] + [card_out]


# ---- a card of the hero's own, every 5 levels ---------------------------------------------------


def forges_owed(sheet: dict[str, Any]) -> int:
    """Cards the hero may still make: one for every 5 levels reached, less those made."""
    made = int((sheet.get("deck") or {}).get("forged", 0))
    return max(0, int(sheet.get("level", 1)) // FORGE_EVERY - made)


def view(sheet: dict[str, Any]) -> dict[str, Any]:
    rec = sheet.get("deck") or {}
    return {
        "offers": [{**o, "cards": [{**c, "text": cat.card_text(c)} for c in o["cards"]]} for o in rec.get("offers") or []],
        "forges": forges_owed(sheet),
        "trainer_price": trainer_price(int(sheet.get("level", 1))),
    }


def library(sheet: dict[str, Any]) -> dict[str, Any]:
    """Every card a hero can be offered: their gimmick's own (their class's lanes marked) and
    the neutral library, at their level, with the ones they already have marked."""
    level = int(sheet.get("level", 1))
    owned = {c.get("key") for c in decks.collection(sheet)}
    gid = gm.of_sheet(sheet)
    g = gm.get(gid)
    lanes = set(gm.lanes_of(sheet, gid))

    def row(r: dict[str, Any], group: str) -> dict[str, Any]:
        c = rcp.build(r, level)
        return {"key": r["key"], "name": gm.card_name(sheet, r["key"], c["name"]), "type": c["type"], "cost": c["cost"],
                "rarity": r.get("rarity", "common"), "text": cat.card_text(c), "group": group,
                "lane": (g.lanes.get(r.get("lane") or "", "") if g else ""), "class_lane": r.get("lane") in lanes,
                "owned": r["key"] in owned}  # fmt: skip

    def pooled(i: int, d: dict[str, Any]) -> dict[str, Any]:
        c = _pool_card(sheet, i, d, d.get("rarity") or "common")
        return {"key": c["key"], "name": c["name"], "type": c["type"], "cost": c["cost"], "rarity": c["rarity"],
                "text": cat.card_text(c), "group": "class", "lane": "", "class_lane": True, "owned": c["key"] in owned}  # fmt: skip

    order = {"common": 0, "uncommon": 1, "rare": 2}
    own = sorted((pooled(i, d) for i, d in enumerate(class_pool(sheet))), key=lambda x: (order.get(x["rarity"], 3), x["name"]))
    mine = own + sorted((row(r, "gimmick") for r in (g.recipes if g else [])), key=lambda x: (order.get(x["rarity"], 3), x["name"]))
    plain = sorted((row(r, "neutral") for r in rcp.NEUTRAL), key=lambda x: (order.get(x["rarity"], 3), x["name"]))
    return {"gimmick": g.name if g else None, "cards": mine + plain}
