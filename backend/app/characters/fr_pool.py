"""Free rein class pools: the world model composes a class's own cards from the block library.

In a world with the free rein add-on, the first time a class is used the world model designs
``POOL_SIZE`` cards for it, the same way a hero designs a card every 5 levels (forge.py): a
name, a type, a cost, a target and up to three parts from a menu of the game's effects and the
class's gimmick's, each with a share of the card's strength, plus a rarity. Code sets every
number on the value curve at the hero's level when the card is offered.

Code then checks the pool: each card is made at levels 1, 25, 50 and 100, and anything code had to
change (a part not on the menu, a part that didn't fit and was dropped, a card that became a
plain one) goes back to the model. The class's deck with the pool in it then plays simulated
fights at ranks 1, 5 and 10 against the game's fun targets. Misses go back to the model, up
to ``REVISIONS`` rounds. Cards code still had to change are left out; if the deck as a whole
still misses the targets, the class keeps only the game's own recipes (no pool).

The pool is saved on the class (``card_pool``, with ``card_pool_report``) and carried on each
hero's sheet. Card rewards then offer pool cards next to the gimmick's own recipes.
"""

from __future__ import annotations

import json
import logging
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from app.llm.structured import LLMService
from app.play.cards import forge
from app.play.cards import gimmicks as gm
from app.rules import levels as lv
from app.rules import sim
from app.storage.world_store import WorldStore
from app.worldgen.schemas import LooseEnum

log = logging.getLogger(__name__)

POOL_SIZE = 8
REVISIONS = 3
LEVELS = (1, 25, 50, 100)  # the whole level range, past the class data at 50
RARITIES = ("common", "uncommon", "rare")

Rarity = Enum("Rarity", {r: r for r in RARITIES}, type=str)


class PoolCard(forge.ForgeDraft):
    rarity: LooseEnum(Rarity) = Field("common", description="common, uncommon or rare")  # type: ignore[valid-type]


class ClassPool(BaseModel):
    """Free rein: a class's own cards, composed from the part menu."""

    cards: list[PoolCard] = Field(min_length=1, max_length=POOL_SIZE + 2)


def _sheet(role: str, gid: str, level: int) -> dict[str, Any]:
    s = sim.hero(role, lv.rank(level), gimmick=gid)
    s["level"] = level
    return s


def _plain(d: dict[str, Any]) -> dict[str, Any]:
    out = {k: getattr(v, "value", v) for k, v in d.items()}
    out["keywords"] = [getattr(k, "value", k) for k in d.get("keywords") or []]
    out["parts"] = [{"part": str(p.get("part") or ""), "share": float(p.get("share", 0.5))} for p in d.get("parts") or []]
    if out.get("rarity") not in RARITIES:
        out["rarity"] = "common"
    return out


def check_card(role: str, gid: str, draft: dict[str, Any]) -> list[str]:
    """What code had to change to make the card at levels 1, 25, 50 and 100 (none: it fits)."""
    notes: list[str] = []
    for level in LEVELS:
        forge.compose(draft, _sheet(role, gid, level), draft.get("rarity") or "common", key="pool:check", notes=notes)
    seen: set[str] = set()
    return [n for n in notes if not (n in seen or seen.add(n))]


def judge(role: str, gid: str, drafts: list[dict[str, Any]], n: int = 12) -> list[str]:
    misses = []
    t = sim.TARGETS
    for rank in sim.RANKS:
        r = sim.fights(role, rank, n=n, encounters=sim.ORDINARY, gimmick=gid, cards=drafts)
        if r["win"] < t["ordinary_win"]:
            misses.append(f"the class wins only {r['win']:.0%} of ordinary fights at rank {rank}")
        lo, hi = t["rounds"]
        if not lo <= r["rounds"] <= hi:
            misses.append(f"its fights last {r['rounds']:.1f} rounds at rank {rank}")
        if r["win"] and r["hp_left"] > t["hp_left"]:
            misses.append(f"it is almost never hurt at rank {rank}")
    return misses


def _task(klass: dict[str, Any], gid: str) -> str:
    g = gm.get(gid)
    parts = forge.menu(gid)
    lines = "\n".join(f"- {pid}: {forge._part_text(e)}" for pid, e in parts.items())
    d = klass.get("data") or {}
    word = gm.clean_word(d.get("gimmick_word"), g.resource) if g else ""
    return (
        f"FREE REIN: design {POOL_SIZE} cards of {klass['name']}'s own for a deck-building card battler. "
        f"{(d.get('description') or '')[:300]}\n"
        + (f"Its deck turns on {g.name} ({word}): {g.blurb}\n" if g else "")
        + "Heroes get 3 Actions a turn and draw 5 cards. For each card give a name (2-4 words), a type "
        "(attack, guard, spell, technique or gambit), an Action cost (0-3; dearer cards are stronger), a target, "
        "a rarity (common, uncommon or rare; about half common) and 1-3 parts by id from the menu below, each "
        "with a share of the card's strength. Code sets every number from the level, cost and rarity. Mix "
        "attacks, defence and cards that use the gimmick.\n"
        f"Parts (numbers are only examples):\n{lines}"
    )


async def compose_pool(llm: LLMService, store: WorldStore, klass: dict[str, Any]) -> dict[str, Any]:
    """The class's pool and a report of how it went (an empty pool: the game's own cards)."""
    d = klass.get("data") or {}
    gid = d.get("gimmick")
    report: dict[str, Any] = {"rounds": 0, "misses": [], "standard": False}
    if not gm.get(gid):
        return {"cards": [], "report": report}
    role = d.get("role", "martial")
    role = getattr(role, "value", role)
    messages = [
        {"role": "system", "content": "You design cards for a deck-building card battler inside a tabletop RPG. "
                                      "Reply with one JSON object."},  # fmt: skip
        {"role": "user", "content": _task(klass, gid)},
    ]
    kept: list[dict[str, Any]] = []
    for round_ in range(REVISIONS + 1):
        try:
            reply = await llm.generate_json("worldgen", ClassPool, messages)
        except Exception as exc:  # noqa: BLE001 - a model that can't answer leaves the game's cards
            log.warning("Free rein card pool for %s failed: %s", klass["name"], exc)
            break
        drafts = [_plain(c.model_dump(mode="json")) for c in reply.cards[:POOL_SIZE]]
        misses: list[str] = []
        kept = []
        for c in drafts:
            why = check_card(role, gid, c)
            misses += why
            if not why:
                kept.append(c)
        if not misses:
            misses = judge(role, gid, kept)
        report.update(rounds=round_, misses=misses[:20])
        if not misses:
            break
        messages += [{"role": "assistant", "content": json.dumps({"cards": drafts})},
                     {"role": "user", "content": "The game checked your cards. Fix these:\n" + "\n".join(f"- {m}" for m in misses[:16])
                      + f"\nDesign all {POOL_SIZE} cards again."}]  # fmt: skip
    if report["misses"] and (not kept or judge(role, gid, kept)):
        report["standard"] = True  # still off the targets: the game's own cards only
        kept = []
    report["kept"] = len(kept)
    return {"cards": kept, "report": report}


async def ensure(llm: LLMService, store: WorldStore, class_id: str) -> list[dict[str, Any]]:
    """The class's free rein pool, composing it the first time (saved even when it fails,
    so it's asked once)."""
    klass = store.get_entity(class_id)
    if not klass:
        return []
    data = klass["data"]
    if "card_pool" in data:
        return data["card_pool"] or []
    got = await compose_pool(llm, store, klass)
    store.put_entity("class", klass["name"], {**data, "card_pool": got["cards"], "card_pool_report": got["report"]},
                     entity_id=class_id)  # fmt: skip
    if gm.get(data.get("gimmick")):
        _codex(store, klass, got)
    return got["cards"]


def _codex(store: WorldStore, klass: dict[str, Any], got: dict[str, Any]) -> None:
    """A codex page with the class's own cards as the model composed them (at level 1)."""
    from app.play.cards import catalog as cat

    d = klass["data"]
    role = getattr(d.get("role", "martial"), "value", d.get("role", "martial"))
    s = _sheet(role, d["gimmick"], 1)
    lines = [f"The cards {klass['name']} composed for itself in this free rein world (numbers at level 1; they grow with the hero)."]
    for i, draft in enumerate(got["cards"]):
        c = forge.compose(draft, s, draft.get("rarity") or "common", key=f"pool:{i}")
        lines.append(f"- **{c['name']}** ({c['rarity']}, {c['cost']} Action{'s' if c['cost'] != 1 else ''}): {cat.card_text(c)}")
    r = got["report"]
    if r.get("standard"):
        lines.append("\n*The model's cards missed the game's targets after revision, so this class uses the game's own cards.*")
    if r.get("misses"):
        lines.append("\n*Still missing after revision:* " + "; ".join(r["misses"][:6]))
    store.add_lore(f"Class cards: {klass['name']}", "world", "\n".join(lines), tags=["free-rein"])
