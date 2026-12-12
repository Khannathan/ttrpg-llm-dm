"""A class's own names for its gimmick's cards.

Every gimmick card has a plain name of its own (Flowing Jab, Feed the Bond). The first time a
hero or companion of a class is made, the DM model renames that class's gimmick cards to fit
the class and the world, in one small reply: a list of names in the order given. Code keeps
every rule; only the names change. A reply that's short, long, empty or odd keeps the plain
name for any card it doesn't fit. Saved on the class as ``card_names`` ({recipe key: name})
and carried on each hero's sheet (``sheet["class"]["card_names"]``).
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, Field

from app.llm.gate import background
from app.llm.client import LLMError
from app.llm.structured import LLMService
from app.llm.structured import job as llm_job
from app.storage.world_store import WorldStore

log = logging.getLogger(__name__)

NAME_MAX = 28


class CardNames(BaseModel):
    names: list[str] = Field(description="One new name per card, in the order given (2-4 words each)")


def _cards(gid: str) -> list[dict[str, Any]]:
    from app.play.cards import catalog as cat
    from app.play.cards import gimmicks as gm
    from app.play.cards import recipes as rcp

    g = gm.get(gid)
    out = []
    for r in g.recipes if g else []:
        try:
            c = rcp.build(r["key"], 1)
        except Exception:  # noqa: BLE001 - a card that won't build keeps its name
            continue
        out.append({"key": r["key"], "name": c["name"], "text": cat.card_text(c)[:90]})
    return out


def _messages(store: WorldStore, klass: dict[str, Any], cards: list[dict[str, Any]]) -> list[dict[str, str]]:
    from app.play.cards import gimmicks as gm

    ov = store.get_meta("overview") or {}
    d = klass.get("data") or {}
    g = gm.get(d.get("gimmick"))
    word = gm.clean_word(d.get("gimmick_word"), g.resource) if g else ""
    lines = "\n".join(f"{i + 1}. {c['name']}: {c['text']}" for i, c in enumerate(cards))
    return [
        {"role": "system", "content": "You name cards for a deck-building card game set in a tabletop world. "
                                      "Reply with one JSON object."},  # fmt: skip
        {"role": "user", "content": (
            f"WORLD: {ov.get('name', '')} - {ov.get('tagline', '')}\n"
            f"CLASS: {klass['name']}. {(d.get('description') or '')[:400]}\n"
            f"Its deck is built around {g.name if g else 'its gimmick'}" + (f", which it calls {word}" if word else "") + ".\n\n"
            f"Rename these {len(cards)} cards so they sound like this class in this world. Keep each name short "
            f"(2-4 words), fitting what the card does. Give exactly {len(cards)} names, in the same order:\n{lines}"
        )},
    ]  # fmt: skip


def _clean(name: Any) -> str:
    n = " ".join(str(name or "").split()).strip(" .,:;!\"'")
    if not n or len(n) > NAME_MAX or not any(ch.isalpha() for ch in n):
        return ""
    return n[:1].upper() + n[1:]


def fit(cards: list[dict[str, Any]], names: list[str]) -> dict[str, str]:
    """The names that fit, by recipe key: in order, none repeated, none taken from a card
    already named that way."""
    out: dict[str, str] = {}
    used = {c["name"].lower() for c in cards}
    for c, raw in zip(cards, names):
        n = _clean(raw)
        if n and n.lower() not in used:
            used.add(n.lower())
            out[c["key"]] = n
    return out


async def ensure(llm: LLMService, store: WorldStore, class_id: str) -> dict[str, str]:
    """The class's card names, asking the model the first time (saved even when it fails,
    so it's asked once)."""
    klass = store.get_entity(class_id)
    if not klass:
        return {}
    data = klass["data"]
    if "card_names" in data:
        return data["card_names"] or {}
    from app.play.cards import gimmicks as gm

    if not gm.get(data.get("gimmick")):
        return {}
    cards = _cards(data["gimmick"])
    names: dict[str, str] = {}
    try:
        with llm_job("drafts"), background():
            reply = await llm.generate_json("dm", CardNames, _messages(store, klass, cards))
        names = fit(cards, reply.names)
    except LLMError as exc:
        log.warning("Couldn't name the cards of %s, keeping their own names: %s", klass["name"], exc)
    store.put_entity("class", klass["name"], {**data, "card_names": names}, entity_id=class_id)
    return names


def sync(store: WorldStore, sheet: dict[str, Any]) -> None:
    """Keep the sheet's copy of its class's gimmick (and card names) in step with the class."""
    klass = store.get_entity((sheet.get("class") or {}).get("id") or "")
    if not klass:
        return
    d = klass["data"]
    for k in ("gimmick", "gimmick_word", "gimmick_lanes", "card_names", "card_pool"):
        if d.get(k):
            sheet["class"][k] = d[k]
