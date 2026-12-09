"""Free rein cards: the model designs each class ability's card itself.

In a free rein world, once a class's abilities exist (app/characters/powers.py), the world
model designs the card each combat ability becomes: its Action cost, target, effects with
their numbers, and keywords, at the level the ability is learned. Code checks every card
against the world's own value curve (catalog.check, with the world's rulebook active),
then plays the class's whole deck through simulated fights at ranks 1, 5 and 10. Misses go
back to the model, up to three rounds; cards still off the curve use the game's own design
("standard numbers"), and if the deck as a whole still misses the fun targets every card
does.

A design is kept on the ability (``design``); ``catalog.ability_card`` grows its numbers
with the hero's level from the level it was designed at, as the game's own cards grow.
"""

from __future__ import annotations

import json
import logging
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from app.llm.structured import LLMService
from app.play.cards import catalog as cat
from app.rules import levels as lv
from app.rules import sim
from app.storage.world_store import WorldStore
from app.worldgen.schemas import LooseEnum, Short

log = logging.getLogger(__name__)
REVISIONS = 3
DOS = ("damage", "guard", "ward", "heal", "status", "might", "draw", "action", "cleanse")
KWS = ("reach", "keep", "setup", "followup", "taunt", "fade", "opening")

Do = Enum("Do", {d: d for d in DOS}, type=str)
Target = Enum("Target", {t: t for t in cat.TARGETS if t != "none"}, type=str)
Kw = Enum("Kw", {k: k for k in KWS}, type=str)


class EffectDraft(BaseModel):
    do: LooseEnum(Do)
    amount: int = Field(0, description="damage/guard/ward/heal/might: how much")
    hits: int = Field(1, description="damage: how many times it hits (1-3)")
    status: str = Field("", description="status: which status (from the list)")
    stacks: int = Field(1, description="status: how many stacks")
    n: int = Field(1, description="draw/action: how many")


class CardDraft(BaseModel):
    ability: Short = Field(description="The ability's name, exactly as given")
    cost: int = Field(description="Actions it costs: 0-3")
    target: LooseEnum(Target)
    effects: list[EffectDraft] = Field(description="1-3 effects, in order")
    keywords: list[LooseEnum(Kw)] = Field(default_factory=list)


class CardDrafts(BaseModel):
    """Free rein: the card each of a class's abilities becomes."""

    cards: list[CardDraft]


def _level(p: dict[str, Any]) -> int:
    return lv.first_level(int(p.get("level", 1)))


def _card(p: dict[str, Any], design: dict[str, Any]) -> dict[str, Any]:
    """The design as a card at the level it was designed for (for checking)."""
    effects = []
    for e in design["effects"]:
        e = {k: v for k, v in e.items() if v not in ("", None)}
        if e["do"] != "status":
            e.pop("status", None)
            e.pop("stacks", None)
        if e["do"] not in ("draw", "action"):
            e.pop("n", None)
        if e["do"] != "damage":
            e.pop("hits", None)
        if e["do"] in ("status", "draw", "action", "cleanse"):
            e.pop("amount", None)
        effects.append(e)
    tier = int(p.get("tier", 0))
    effect = p.get("effect")
    return cat.card(
        f"ability:{p.get('id') or p['name']}", p["name"], cat.SPELL_TYPE.get(effect, "spell"), int(design["cost"]),
        design["target"], effects, list(design.get("keywords") or []), tier=tier,
        spend={"kind": p.get("kind") or "spell", "tier": tier, "id": p.get("id") or p["name"]} if tier >= 1 else None,
    )  # fmt: skip


def check_design(p: dict[str, Any], raw: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
    name = p["name"]
    try:
        cost = int(raw.get("cost"))
    except (TypeError, ValueError):
        return None, [f"{name}: no cost"]
    if not 0 <= cost <= 3:
        return None, [f"{name}: cost {cost} must be 0-3"]
    effects = []
    for e in (raw.get("effects") or [])[:3]:
        do = getattr(e.get("do"), "value", e.get("do"))
        if do not in DOS:
            continue
        if do == "status" and e.get("status") not in cat.STATUS_PRICE:
            return None, [f"{name}: unknown status {e.get('status')!r}"]
        if do == "status" and e.get("status") == "stunned" and int(p.get("tier", 0)) < 2:
            return None, [f"{name}: only tier 2+ abilities may stun"]
        effects.append({"do": do, "amount": max(0, int(e.get("amount") or 0)), "hits": max(1, min(3, int(e.get("hits") or 1))),
                        "status": e.get("status") or "", "stacks": max(1, min(10, int(e.get("stacks") or 1))),
                        "n": max(1, min(2, int(e.get("n") or 1)))})  # fmt: skip
    if not effects:
        return None, [f"{name}: no effects"]
    design = {"cost": cost, "target": getattr(raw.get("target"), "value", raw.get("target")), "effects": effects,
              "keywords": [getattr(k, "value", k) for k in raw.get("keywords") or [] if getattr(k, "value", k) in KWS],
              "level": _level(p)}  # fmt: skip
    if design["target"] not in cat.TARGETS:
        return None, [f"{name}: unknown target"]
    problems = cat.check(_card(p, design), design["level"])
    if problems:
        return None, [f"{name}: {'; '.join(problems)}"]
    return design, []


def combat(progression: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [p for p in progression if p.get("effect") in cat.SPELL_TYPE]


def judge(role: str, progression: list[dict[str, Any]], n: int = 16) -> list[str]:
    misses = []
    t = sim.TARGETS
    for rank in (1, 5, 10):
        r = sim.fights(role, rank, n=n, encounters=sim.ORDINARY, progression=progression)
        if r["win"] < t["ordinary_win"]:
            misses.append(f"the class wins only {r['win']:.0%} of ordinary fights at rank {rank}")
        lo, hi = t["rounds"]
        if not lo <= r["rounds"] <= hi:
            misses.append(f"its fights last {r['rounds']:.1f} rounds at rank {rank}")
        if r["win"] and r["hp_left"] > t["hp_left"]:
            misses.append(f"it is almost never hurt at rank {rank}")
    return misses


def _task(klass: dict[str, Any], abilities: list[dict[str, Any]], statuses: list[str]) -> str:
    lines = []
    for p in abilities:
        b = cat.budget(cat.ability_cost(int(p.get("tier", 0))), _level(p), int(p.get("tier", 0)))
        lines.append(f"- {p['name']} (level {_level(p)}, {p['effect']}, tier {p.get('tier', 0)}"
                     f"{', area' if p.get('area') else ''}): {p.get('description', '')[:100]} "
                     f"[a {cat.ability_cost(int(p.get('tier', 0)))}-Action card of this tier is worth about {b:.0f}]")  # fmt: skip
    prices = ", ".join(f"{k} {cat.PRICE[k]:g}" for k in ("damage", "guard", "ward", "heal", "might", "draw", "action", "cleanse"))
    sp = ", ".join(f"{k} {v:g}/stack" for k, v in cat.STATUS_PRICE.items())
    return (
        f"FREE REIN: design the card each of {klass['name']}'s abilities becomes in card fights, with your own "
        "numbers, at the level it is learned. Heroes get 3 Actions a turn and draw 5 cards. A card's value is the "
        f"sum of its effects: {prices} per point; statuses {sp}; damage to a row or every foe x"
        f"{cat._rb.num('cards.area_factor'):g}, help to every ally x{cat._rb.num('cards.allies_factor'):g}. Keywords add a "
        "little (reach 0.5, keep 1, setup 1, taunt 1); fade lets a card carry 1/0.7 as much. Each card must be "
        "worth within 20% of what its cost buys at its level (given below); you may change the cost (0-3). "
        "Statuses you may use: " + ", ".join(statuses) + ".\n" + "\n".join(lines)
    )


async def design_cards(llm: LLMService, store: WorldStore, klass: dict[str, Any], progression: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Give each combat ability its free rein design (or none: the game's own)."""
    abilities = combat(progression)
    if not abilities:
        return progression
    role = klass["data"].get("role", "martial")
    statuses = list(cat.STATUS_PRICE)
    messages = [
        {"role": "system", "content": "You design cards for a deck-building card battler inside a tabletop RPG. Reply with one JSON object."},
        {"role": "user", "content": _task(klass, abilities, statuses)},
    ]
    report: dict[str, Any] = {"rounds": 0, "misses": [], "standard": []}
    designs: dict[str, dict[str, Any]] = {}
    for round_ in range(REVISIONS + 1):
        try:
            drafts = (await llm.generate_json("worldgen", CardDrafts, messages)).model_dump(mode="json")
        except Exception as exc:  # noqa: BLE001 - a model that can't answer leaves the game's cards
            log.warning("Free rein cards for %s failed: %s", klass["name"], exc)
            break
        by = {d["ability"].strip().lower(): d for d in drafts["cards"]}
        designs, misses = {}, []
        for p in abilities:
            raw = by.get(p["name"].strip().lower())
            design, why = check_design(p, raw) if raw else (None, [f"{p['name']}: no card"])
            misses += why
            if design:
                designs[p["name"]] = design
        trial = [{**p, "design": designs[p["name"]]} if p["name"] in designs else p for p in progression]
        if not misses:
            misses = judge(role, trial)
        report.update(rounds=round_, misses=misses)
        if not misses:
            break
        messages += [{"role": "assistant", "content": json.dumps(drafts)},
                     {"role": "user", "content": "The game checked your cards. Fix these:\n" + "\n".join(f"- {m}" for m in misses[:16])
                      + "\nDesign every card again."}]  # fmt: skip
    deck_misses = [m for m in report["misses"] if not any(m.startswith(p["name"] + ":") for p in abilities)]
    if deck_misses:  # the deck as a whole still misses: every card goes back to the game's
        designs = {}
    report["standard"] = [p["name"] for p in abilities if p["name"] not in designs]
    out = [{**p, "design": designs[p["name"]]} if p["name"] in designs else {k: v for k, v in p.items() if k != "design"}
           for p in progression]  # fmt: skip
    book = store.get_world_meta("card_designs") or {}
    book[klass["name"]] = report
    store.set_world_meta("card_designs", book)
    _codex(store, klass["name"], out, report)
    return out


def _codex(store: WorldStore, name: str, progression: list[dict[str, Any]], report: dict[str, Any]) -> None:
    """A codex page with the class's cards as the model designed them (part of the Balance report)."""
    lines = [f"How {name}'s abilities play in card fights in this free rein world."]
    for p in combat(progression):
        if p.get("design"):
            c = cat.ability_card(p, _level(p))
            lines.append(f"- **{p['name']}** ({c['cost']} Action{'s' if c['cost'] != 1 else ''}): {cat.card_text(c)}")
        else:
            lines.append(f"- **{p['name']}**: standard numbers")
    if report["misses"]:
        lines.append("\n*Still missing after revision:* " + "; ".join(report["misses"][:6]))
    store.add_lore(f"Card designs: {name}", "world", "\n".join(lines), tags=["free-rein"])
