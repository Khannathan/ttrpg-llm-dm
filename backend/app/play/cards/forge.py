"""A card of the hero's own, made every 5 levels (rewards.forges_owed).

The player says what they want ("a shield bash that leaves them dazed"). The DM model answers
with a name and up to three parts picked from a menu: the game's own effects plus the hero's
gimmick's, each with a share of the card's strength. Code copies each part from a card the
game already has (so every part is one the engine knows how to play), sets the numbers on the
value curve at the hero's level (``recipes.build``, as rare), and checks the card. A part the
model makes up is dropped; a draft that still won't fit falls back to a plain card of the type
it asked for. The player can ask again as often as they like before keeping one.
"""

from __future__ import annotations

import copy
import logging
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from app.llm.client import LLMError
from app.llm.structured import LLMService
from app.llm.structured import job as llm_job
from app.play.cards import catalog as cat
from app.play.cards import gimmicks as gm
from app.play.cards import recipes as rcp
from app.worldgen.schemas import LooseEnum, Short

log = logging.getLogger(__name__)

RARITY = "rare"
MAX_PARTS = 3
TYPES = ("attack", "guard", "spell", "technique", "gambit")
KEYWORDS = ("reach", "keep", "setup", "followup", "taunt", "fade", "opening", "pierce", "drain", "echo", "recycle", "charge")

CardType = Enum("CardType", {t: t for t in TYPES}, type=str)
Target = Enum("Target", {t: t for t in cat.TARGETS if t != "none"}, type=str)
Keyword = Enum("Keyword", {k: k for k in KEYWORDS}, type=str)


class Part(BaseModel):
    part: Short = Field(description="A part id from the menu")
    share: float = Field(0.5, ge=0.05, le=1.0, description="How much of the card's strength goes to this part")


class ForgeDraft(BaseModel):
    name: Short = Field(description="The card's name, 2-4 words")
    type: LooseEnum(CardType) = Field(description="attack, guard, spell, technique or gambit")  # type: ignore[valid-type]
    cost: int = Field(1, ge=0, le=3, description="Actions it costs, 0-3")
    target: LooseEnum(Target) = Field(description="Who it is aimed at")  # type: ignore[valid-type]
    parts: list[Part] = Field(min_length=1, max_length=MAX_PARTS)
    keywords: list[LooseEnum(Keyword)] = Field(default_factory=list, max_length=2)  # type: ignore[valid-type]
    flavour: Short = Field("", description="One short line of flavour")


# ---- the menu ---------------------------------------------------------------------------------


def _shared(obj: Any) -> bool:
    if isinstance(obj, rcp.S):
        return True
    if isinstance(obj, dict):
        return any(_shared(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_shared(v) for v in obj)
    return False


def _part_id(e: dict[str, Any]) -> str:
    if e["do"] == "status":
        return f"status:{e['status']}"
    if e["do"] == "create":
        return f"create:{e.get('card')}"
    if e["do"] == "stance":
        return f"stance:{e.get('to')}"
    if e["do"] == "element":
        return f"element:{e.get('el')}"
    if e["do"] == "build":
        return f"build:{e.get('kind')}"
    return e["do"]


SKIP = {"if", "scale", "on"}  # parts copied plain: no conditions or scaling


def menu(gid: str | None) -> dict[str, dict[str, Any]]:
    """Part id -> a template effect, from the neutral library and the gimmick's own cards."""
    out: dict[str, dict[str, Any]] = {}
    g = gm.get(gid)
    recipes = list(rcp.NEUTRAL) + (list(g.recipes) if g else [])
    for r in recipes:
        for e in r["effects"]:
            if any(k in e for k in SKIP) or e["do"] in ("junk",):
                continue
            pid = _part_id(e)
            if pid not in out:
                out[pid] = copy.deepcopy(e)
    return out


def _part_text(e: dict[str, Any]) -> str:
    probe = rcp._fill(copy.deepcopy(e), 2.0)  # a sample number, just for the words
    return cat._effect_text(probe, "foe" if e["do"] in ("damage", "status") or (gm.EFFECTS.get(e["do"]) and gm.EFFECTS[e["do"]].on_foe) else "self")


def _with_share(e: dict[str, Any], share: float) -> dict[str, Any]:
    out = copy.deepcopy(e)
    for k, v in list(out.items()):
        if isinstance(v, rcp.S):
            out[k] = rcp.S(share)
    if out["do"] == "status" and "stacks" in out and not isinstance(out["stacks"], rcp.S):
        out["stacks"] = rcp.S(max(0.1, share * 0.4))
    return out


# ---- making the card ---------------------------------------------------------------------------


def compose(draft: dict[str, Any], sheet: dict[str, Any], rarity: str = RARITY, key: str = "forged",
            notes: list[str] | None = None) -> dict[str, Any]:
    """The card a draft stands for, on the curve at the hero's level. ``notes`` collects what
    code had to change to make it fit (a free rein class pool sends them back to the model)."""
    gid = gm.of_sheet(sheet)
    parts = menu(gid)
    level = int(sheet.get("level", 1))
    notes = notes if notes is not None else []
    rarity = rarity if rarity in ("common", "uncommon", "rare", "epic") else RARITY
    name = str(draft.get("name") or "Signature Move")[:40]
    type_ = draft.get("type") if draft.get("type") in TYPES else "attack"
    target = draft.get("target") if draft.get("target") in cat.TARGETS and draft.get("target") != "none" else "foe"
    cost = max(0, min(3, int(draft.get("cost", 1))))
    effects = []
    for p in (draft.get("parts") or [])[:MAX_PARTS]:
        pid = str(p.get("part") or "").strip()
        t = parts.get(pid)
        if t is not None:
            effects.append(_with_share(t, float(p.get("share", 0.5))))
        else:
            notes.append(f"{name}: there is no part {pid!r} on the menu")
    if not any(_shared(e) for e in effects):  # nothing for the budget to go into
        main = {"attack": "damage", "guard": "guard", "spell": "damage"}.get(type_, "damage")
        effects.insert(0, _with_share(parts[main], 1.0))
    if target in ("self", "ally", "all_allies") and any(e["do"] in ("damage",) for e in effects):
        target = "foe"
    kws = [k for k in draft.get("keywords") or [] if k in KEYWORDS][:2]
    if any(e["do"] == "action" for e in effects) and "fade" not in kws:
        kws.append("fade")  # a card that gives Actions must Fade
    tier = 2 if any(e.get("status") == "stunned" for e in effects) else 0
    recipe = rcp.R(key, name, type_, cost, target, effects, tuple(kws),
                   rarity=rarity, **({"gimmick": gid} if gid and any(e["do"] in gm.EFFECTS for e in effects) else {}),
                   **({"tier": tier} if tier else {}))  # fmt: skip
    for attempt in range(MAX_PARTS + 1):
        try:
            c = rcp.build(recipe, level, rarity)
        except Exception:  # noqa: BLE001 - a draft the builder can't fit loses its last part
            c = None
        if c is not None and not cat.check(c, level):
            break
        if len(recipe["effects"]) <= 1:
            notes.append(f"{name}: it can't be made at level {level} as asked, so it became a plain card")
            recipe = {**recipe, "effects": [_with_share(parts["damage" if type_ != "guard" else "guard"], 1.0)], "keywords": []}
            c = rcp.build(recipe, level, rarity)
            break
        notes.append(f"{name}: its last part ({recipe['effects'][-1]['do']}) didn't fit at level {level} and was dropped")
        recipe = {**recipe, "effects": recipe["effects"][:-1]}
    c["key"] = key
    c["rarity"] = rarity
    c["source"] = "forged" if key == "forged" else "class"
    c["flavour"] = str(draft.get("flavour") or "")[:200]
    return c


def _messages(sheet: dict[str, Any], prompt: str, parts: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    klass = sheet.get("class") or {}
    g = gm.get(gm.of_sheet(sheet))
    lines = "\n".join(f"- {pid}: {_part_text(e)}" for pid, e in parts.items())
    return [
        {"role": "system", "content": "You design one card for a deck-building card game, from a fixed menu of parts. "
                                      "Code sets every number. Reply with one JSON object."},  # fmt: skip
        {"role": "user", "content": (
            f"HERO: {sheet.get('name', '')}, a level {sheet.get('level', 1)} {klass.get('name', '')}"
            + (f" whose deck turns on {g.name}" if g else "") + f".\nTHE PLAYER WANTS: {prompt.strip()[:300]}\n\n"
            f"Pick 1-{MAX_PARTS} parts by id (numbers here are only examples) and how much of the card's strength each gets:\n"
            f"{lines}\n\nAlso give the card's name, type, Action cost (0-3; dearer cards are stronger) and target."
        )},
    ]  # fmt: skip


async def design(llm: LLMService, sheet: dict[str, Any], prompt: str) -> dict[str, Any]:
    """A draft card for the player to keep or ask again."""
    parts = menu(gm.of_sheet(sheet))
    try:
        with llm_job("drafts"):
            reply = await llm.generate_json("dm", ForgeDraft, _messages(sheet, prompt, parts))
        draft = reply.model_dump(mode="json")
    except LLMError as exc:
        log.warning("Couldn't design a card, making a plain one: %s", exc)
        draft = {"name": "Signature Strike", "type": "attack", "cost": 1, "target": "foe", "parts": [{"part": "damage", "share": 1.0}]}
    return compose(draft, sheet)
