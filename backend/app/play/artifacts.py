"""Artifacts of Power (add-on ruleset).

Each world boss guards one artifact (a weapon, armor or a cape), and only one of each
exists in the world (``META`` keeps who holds which). It drops when the boss falls, at
``BASE_CHANCE`` plus ``PER_KILL`` for every time anyone has killed that boss, up to
``MAX_CHANCE``. An artifact can be traded like any item; if its holder's character is
deleted it goes back to its boss (``release_held``).

An artifact is a unique item that grows: it earns XP in every won fight while worn
(levels 1-``MAX_LEVEL``), and at levels ``TIERS`` it can tier up, for boss essence (which
every boss drops). Each tier-up offers 2-3 evolutions (named by the DM, with code-set
effects from the passives kit) and the player picks one. Its passives grow with its level
and tier.

A hero can wear one artifact, or two with a cape that carries the rare second-slot
modifier (epic or better capes, about 1 in ``CAPE_SLOT_ODDS``). And with the add-on on, a
hero still at level 1 can design their own level-1 artifact once.
"""

from __future__ import annotations

import random
import uuid
import zlib
from typing import Any

from pydantic import BaseModel, Field

META = "artifacts"
BASE_CHANCE = 0.005
PER_KILL = 0.0001
MAX_CHANCE = 0.10
MAX_LEVEL = 100
TIERS = (20, 40, 60, 80)
ESSENCE_PER_TIER = 5  # times the tier being reached
XP_SHARE = 1.0  # of the fight's XP
CAPE_SLOT_ODDS = 1000
SLOT_BASES = {"weapon": ("longsword", "warhammer", "spear", "greatsword", "longbow", "rapier"), "armor": ("chain_mail", "scale_mail", "studded_leather"), "cape": ("mantle", "cloak")}  # fmt: skip
EPITHETS = ("Heart", "Wrath", "Last Gift", "Crown", "Shadow", "Oath", "Hunger", "Echo")
EVOLVE_KINDS = ("might_start", "ward_start", "guard_first", "draw_first")


class Evolution(BaseModel):
    name: str = Field(..., max_length=40)
    text: str = Field(..., max_length=200, description="One sentence: how the artifact changes")


class Evolutions(BaseModel):
    options: list[Evolution] = Field(..., min_length=2, max_length=3)


class ArtifactError(ValueError):
    pass


def registry(store: Any) -> dict[str, dict[str, Any]]:
    return dict(store.get_world_meta(META) or {})


def _save(store: Any, reg: dict[str, Any]) -> None:
    store.set_world_meta(META, reg)


def _pick(key: str, options: tuple[str, ...]) -> str:
    return options[zlib.crc32(key.encode()) % len(options)]


def entry(store: Any, boss: dict[str, Any]) -> dict[str, Any]:
    """The world boss's artifact (made the first time it's asked for)."""
    reg = registry(store)
    if boss["id"] not in reg:
        slot = _pick(boss["id"], ("weapon", "armor", "cape"))
        reg[boss["id"]] = {
            "boss_id": boss["id"],
            "boss": boss["name"],
            "slot": slot,
            "base": _pick(boss["id"] + ":base", SLOT_BASES[slot]),
            "name": f"{_pick(boss['id'] + ':name', EPITHETS)} of {boss['name']}",
            "kills": 0,
            "held": False,
            "item_id": None,
        }
        _save(store, reg)
    return reg[boss["id"]]


def chance(e: dict[str, Any]) -> float:
    return min(MAX_CHANCE, BASE_CHANCE + PER_KILL * int(e.get("kills", 0)))


def make(name: str, base: str, description: str, level: int, source: str, boss_id: str | None = None) -> dict[str, Any]:
    from app.rules import items as itm

    item = itm.make_item(base, name, "unique", description, source=source, level=1)
    item["level"] = 1  # an artifact grows with its bearer: anyone can take it up
    item["artifact"] = {
        "id": f"art:{uuid.uuid4().hex[:8]}",
        "boss_id": boss_id,
        "level": 1,
        "xp": 0,
        "tier": 0,
        "evolutions": [],
        "offer": None,
        "holder_level": level,
    }
    return item


def on_kill(store: Any, boss: dict[str, Any], rng: random.Random) -> dict[str, Any] | None:
    """A world boss fell: count the kill, and maybe its artifact drops. Returns the item."""
    e = entry(store, boss)
    roll = rng.random() < chance(e) and not e["held"]
    reg = registry(store)
    reg[boss["id"]]["kills"] = int(e["kills"]) + 1
    item = None
    if roll:
        item = make(e["name"], e["base"], f"The artifact {boss['name']} guarded. Only one exists.", 1, boss["name"], boss["id"])
        reg[boss["id"]]["held"] = True
        reg[boss["id"]]["item_id"] = item["id"]
    _save(store, reg)
    return item


def release_held(store: Any, sheet: dict[str, Any]) -> list[str]:
    """A character is deleted: their boss artifacts go back to their bosses."""
    reg = registry(store)
    back = []
    for i in sheet.get("inventory") or []:
        art = i.get("artifact") or {}
        b = art.get("boss_id")
        if b and b in reg:
            reg[b]["held"] = False
            reg[b]["item_id"] = None
            back.append(i["name"])
    if back:
        _save(store, reg)
    return back


def worn(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    return [i for i in sheet.get("inventory") or [] if i.get("equipped") and i.get("artifact")]


def slots(sheet: dict[str, Any]) -> int:
    two = any(i.get("equipped") and i.get("artifact_slot") for i in sheet.get("inventory") or [])
    return 2 if two else 1


def check_equip(sheet: dict[str, Any], item: dict[str, Any]) -> None:
    """Refuse a third (or second) artifact; and taking off the cape that gave the second
    slot while wearing two."""
    if item.get("artifact") and not item.get("equipped"):
        if len([i for i in worn(sheet) if i["id"] != item["id"]]) + 1 > slots(sheet):
            raise ValueError(
                "You can wear one artifact" + (", or two" if slots(sheet) == 2 else " (two with a rare cape that allows it)")
            )


def xp_to_next(level: int) -> int:
    return 60 * level


def gain(sheet: dict[str, Any], xp: int) -> list[str]:
    """Worn artifacts earn XP from a won fight. Returns level-up lines."""
    out = []
    for i in worn(sheet):
        a = i["artifact"]
        a["xp"] = int(a["xp"]) + round(xp * XP_SHARE)
        while int(a["level"]) < MAX_LEVEL and int(a["xp"]) >= xp_to_next(int(a["level"])):
            a["xp"] = int(a["xp"]) - xp_to_next(int(a["level"]))
            cap = TIERS[int(a["tier"])] if int(a["tier"]) < len(TIERS) else MAX_LEVEL
            if int(a["level"]) >= cap:  # waits at the tier gate for its tier-up
                a["xp"] = min(int(a["xp"]), xp_to_next(int(a["level"])))
                break
            a["level"] = int(a["level"]) + 1
            out.append(f"{i['name']} grows: level {a['level']}.")
            if int(a["tier"]) < len(TIERS) and int(a["level"]) == TIERS[int(a["tier"])]:
                out.append(f"{i['name']} strains at its limits: it can tier up with boss essence.")
    return out


def can_tier(item: dict[str, Any]) -> bool:
    a = item["artifact"]
    return int(a["tier"]) < len(TIERS) and int(a["level"]) >= TIERS[int(a["tier"])]


def essence_needed(item: dict[str, Any]) -> int:
    return ESSENCE_PER_TIER * (int(item["artifact"]["tier"]) + 1)


def essence_held(sheet: dict[str, Any]) -> int:
    return sum(int(i.get("qty", 1)) for i in sheet.get("inventory") or [] if (i.get("material") or {}).get("kind") == "essence")


def essence(boss: dict[str, Any], n: int) -> dict[str, Any]:
    from app.rules import items as itm

    item = itm.make_item("material", f"Essence of {boss['name']}", qty=n, source=boss["name"])
    item["price"] = 50
    item["material"] = {"skill": "boss", "kind": "essence", "tier": 4}
    return item


def _use_essence(sheet: dict[str, Any], n: int) -> None:
    from app.rules import items as itm

    for i in list(sheet.get("inventory") or []):
        if n <= 0:
            return
        if (i.get("material") or {}).get("kind") == "essence":
            k = min(n, int(i.get("qty", 1)))
            itm.remove_item(sheet, i["id"], k)
            n -= k


def fallback_options(item: dict[str, Any], rng: random.Random) -> list[dict[str, Any]]:
    from app.play.cards import gear

    kinds = rng.sample(EVOLVE_KINDS, 3)
    return [{"name": f"{item['name'].split(' of ')[0]} {['Unbound', 'Awakened', 'Ascendant'][n]}", "kind": k,
             "text": gear.PASSIVES[k].format(n="more", s="s")} for n, k in enumerate(kinds)]  # fmt: skip


async def offer(llm: Any, store: Any, sheet: dict[str, Any], item: dict[str, Any], rng: random.Random | None = None) -> list[dict[str, Any]]:
    """Pay the essence and lay out 2-3 evolutions to choose from (the DM names them; the
    effects come from the passives kit). Kept on the item until one is chosen."""
    import logging

    from app.play.dm import system_prompt

    if not can_tier(item):
        raise ArtifactError("It isn't ready to tier up")
    a = item["artifact"]
    if a.get("offer"):
        return a["offer"]
    need = essence_needed(item)
    if essence_held(sheet) < need:
        raise ArtifactError(f"Tiering up takes {need} boss essence; you have {essence_held(sheet)}")
    _use_essence(sheet, need)
    rng = rng or random.Random()
    options = fallback_options(item, rng)
    try:
        msgs = [
            {"role": "system", "content": system_prompt(store)},
            {"role": "user", "content": (
                f"The artifact {item['name']} ({item.get('description', '')}) reaches tier {int(a['tier']) + 1}. "
                f"Name {len(options)} evolutions the player can choose between, one for each of these effects in order: "
                + "; ".join(o["text"] for o in options)
                + ". Each: a short evocative name and one sentence on how the artifact changes."
            )},
        ]  # fmt: skip
        out = await llm.generate_json("dm", Evolutions, msgs)
        for o, w in zip(options, out.options):
            o["name"], o["text"] = w.name.strip()[:40] or o["name"], w.text.strip()[:200] or o["text"]
    except Exception:  # noqa: BLE001  (the game names them instead)
        logging.getLogger(__name__).warning("The DM couldn't name the evolutions", exc_info=True)
    a["offer"] = options
    return options


def evolve(item: dict[str, Any], index: int) -> dict[str, Any]:
    a = item["artifact"]
    options = a.get("offer") or []
    if not 0 <= index < len(options):
        raise ArtifactError("Pick one of the evolutions on offer")
    chosen = options[index]
    a["evolutions"].append(chosen)
    a["tier"] = int(a["tier"]) + 1
    a["offer"] = None
    return chosen


def passives(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """What worn artifacts add in card fights: each evolution, grown with level and tier."""
    from app.play.cards import gear

    out = []
    for i in worn(sheet):
        a = i["artifact"]
        level = max(int(sheet.get("level", 1)), int(a["level"]))
        share = 1 + 0.25 * int(a["tier"])
        for evo in a.get("evolutions") or []:
            out.append({"kind": evo["kind"], "n": gear._amount(evo["kind"], level, i, share), "source": i["name"]})
    return out


def design(sheet: dict[str, Any], name: str, slot: str, description: str) -> dict[str, Any]:
    """A hero's own level-1 artifact, designed at the start (once, while at level 1)."""
    from app.rules import items as itm

    if sheet.get("designed_artifact"):
        raise ArtifactError("You have already made your artifact")
    if int(sheet.get("level", 1)) > 1:
        raise ArtifactError("Only a hero at level 1 can design their own artifact")
    if slot not in SLOT_BASES:
        raise ArtifactError("Pick a weapon, armor or a cape")
    name = " ".join(str(name).split())[:40]
    if len(name) < 3:
        raise ArtifactError("Name your artifact")
    base = SLOT_BASES[slot][0]
    if slot == "weapon":
        weapon = next((i for i in sheet.get("inventory") or [] if i.get("equipped") and i["kind"] == "weapon"), None)
        base = weapon["base"] if weapon and weapon["base"] in itm.BASES else base
    item = make(name, base, str(description)[:300] or "An artifact of your own making.", 1, sheet["name"])
    sheet["designed_artifact"] = item["artifact"]["id"]
    itm.add_item(sheet, item)
    return item


def view(sheet: dict[str, Any]) -> dict[str, Any]:
    items = [i for i in sheet.get("inventory") or [] if i.get("artifact")]
    return {
        "artifacts": [
            {
                "id": i["id"],
                "name": i["name"],
                "kind": i["kind"],
                "description": i.get("description", ""),
                "equipped": bool(i.get("equipped")),
                **{k: i["artifact"][k] for k in ("level", "xp", "tier", "evolutions", "offer")},
                "xp_next": xp_to_next(int(i["artifact"]["level"])),
                "next_tier": TIERS[int(i["artifact"]["tier"])] if int(i["artifact"]["tier"]) < len(TIERS) else None,
                "can_tier": can_tier(i),
                "essence_needed": essence_needed(i),
                "boss": bool(i["artifact"].get("boss_id")),
            }
            for i in items
        ],
        "slots": slots(sheet),
        "essence": essence_held(sheet),
        "can_design": not sheet.get("designed_artifact") and int(sheet.get("level", 1)) <= 1,
        "max_level": MAX_LEVEL,
        "tiers": list(TIERS),
    }
