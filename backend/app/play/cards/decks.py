"""A hero's deck from their character sheet: weapon, armor and shield, role card, and the
class (and subclass) abilities they know. No model call: every name already exists.

The **collection** is every card a hero has: those their gear, role and class give (rebuilt
from the sheet each time, so new gear or a new ability shows up at once) plus any cards
they've earned (``sheet["deck"]["earned"]``; how cards are earned is still to be decided).
The **active deck** is the collection less the cards the hero has left out
(``sheet["deck"]["left_out"]``, by stable card id), between ``MIN_DECK`` and ``MAX_DECK``.

Card fights count HP on the card scale (``rules.character.CARD_HP_SCALE``). A sheet already
on it (``hp_scale`` 4) is used as it is; a classic sheet is scaled for the fight.
"""

from __future__ import annotations

import copy
from typing import Any

from app.play.cards import alignment as algn
from app.play.cards import catalog as cat
from app.play.cards import engine as eng
from app.play.cards import feats, gear
from app.rules import abilities as abl
from app.rules.character import CARD_HP_SCALE, hp_scale
from app.rules.items import TRINKETS, equipped, offhand

HP_SCALE = CARD_HP_SCALE
BACK_ROW_ROLES = ("caster", "support")
MIN_DECK = 12
MAX_DECK = 30


def card_factor(sheet: dict[str, Any]) -> int:
    """What the sheet's HP is multiplied by in a card fight (1 once it's on the card scale)."""
    return max(1, CARD_HP_SCALE // hp_scale(sheet))


def key_mod(sheet: dict[str, Any]) -> int:
    """The modifier of the class's key ability (no cap). Cards no longer add it flat: each
    card is scaled by its own ability (``cards.abilities``)."""
    from app.play.cards import abilities as cab

    return cab.mods(sheet)[cab.key_ability(sheet)]


def defense_factor(sheet: dict[str, Any]) -> float:
    """How much this hero's Guard and healing must be scaled to match their HP (see
    ``catalog.scale_defense``): the curve assumes BASE_HERO_HP growing like card power."""
    from app.play.cards.foes import BASE_HERO_HP

    level = int(sheet.get("level", 1))
    return (int(sheet["max_hp"]) * card_factor(sheet)) / (BASE_HERO_HP * cat.power(level))


def given(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """The cards the hero's gear, role and known abilities give, each with a stable ``id``
    ('weapon:versatile:strike#2') so a left-out card stays left out."""
    inv = sheet.get("inventory") or []
    level = int(sheet.get("level", 1))
    factor = defense_factor(sheet)
    deck = cat.starter_deck(
        sheet.get("class_role") or "martial",
        weapon=equipped(inv, "weapon"),
        armor=equipped(inv, "armor"),
        shield=equipped(inv, "shield"),
        abilities=[
            p for p in sheet.get("powers") or [] if p.get("effect") != "utility"
        ],
        level=level,
        mod=0,  # each card is scaled by its own ability below
        offhand=offhand(inv),
        trinkets=[t for t in (equipped(inv, k) for k in TRINKETS) if t],
    )
    deck = with_gimmick(sheet, deck, level)
    # A hero with few abilities (a skirmisher without magic, say) would come up short of a
    # whole deck: their weapon's basic cards fill it.
    basics = [c for c in deck if str(c.get("key", "")).startswith("weapon:")] or list(deck)
    i = 0
    while len(deck) < MIN_DECK and basics:
        deck.append(cat.copy_card(basics[i % len(basics)]))
        i += 1
    from app.play.cards import abilities as cab

    from app.rules import growth

    cap = growth.capstone(sheet)  # level 96 on
    if cap:
        deck.append(cap)
    mastered = growth.mastered(sheet)  # levels 51 on
    rec = sheet.get("deck") or {}
    upgraded = set(rec.get("upgraded") or [])
    removed = set(rec.get("removed") or [])
    seen: dict[str, int] = {}
    out = []
    for c in deck:
        base = f"{c['key']}@{c.get('source') or ''}"
        seen[base] = seen.get(base, 0) + 1
        cid = f"{base}#{seen[base]}"
        if cid in removed:
            continue
        if cid in upgraded:
            c = cat.upgrade(c)
        if mastered and str(c.get("key", "")).startswith("ability:") and c["key"][8:] in mastered:
            c = growth.master(c)
        c["id"] = cid
        cab.apply(c, sheet)
        cat.scale_defense(c, factor)
        out.append(algn.tag(c))
    return out


GIMMICK_BASICS = 3  # weapon cards and Guard cards a hero with a gimmick keeps


def with_gimmick(sheet: dict[str, Any], deck: list[dict[str, Any]], level: int) -> list[dict[str, Any]]:
    """A hero whose class has a gimmick (cards/gimmicks) starts leaner on basics: 3 weapon
    cards, 3 Guard cards and no role card, plus the gimmick's 2 starter cards and 2 of its
    class cards."""
    from app.play.cards import gimmicks as gm
    from app.play.cards import recipes as rcp

    gid = gm.of_sheet(sheet)
    g = gm.get(gid)
    if not g:
        return deck
    out, weapons, guards = [], 0, 0
    for c in deck:
        key = str(c.get("key", ""))
        if key.startswith("role:"):
            continue
        if key.startswith("weapon:") or key.startswith("punch"):
            weapons += 1
            if weapons > GIMMICK_BASICS:
                continue
        if key == "guard:armor":
            guards += 1
            if guards > GIMMICK_BASICS:
                continue
        out.append(c)
    from app.play.cards import abilities as cab
    from app.play.cards.gimmicks import riders

    for c in deck:  # class abilities carry a small piece of the gimmick
        if str(c.get("key", "")).startswith("ability:"):
            c.update(riders.ride(c, gid, level))
    seed = str(sheet.get("id") or sheet.get("name") or "")
    for key in (*g.starters, *gm.class_picks(gid, seed, gm.lanes_of(sheet, gid))):
        c = rcp.build(key, level)
        c["source"] = "gimmick"
        c["name"] = gm.card_name(sheet, key, c["name"])
        c["ability"] = cab.key_ability(sheet)  # the class's key ability strengthens its cards
        for e in c["effects"]:  # its own rule amounts (command, regalia...) grow with it too
            if e["do"] in ("command", "regalia", "sacrifice") and isinstance(e.get("amount"), (int, float)):
                e["amount"] = max(1, round(e["amount"] * cab.factor(cab.mods(sheet)[c["ability"]])))
        out.append(c)
    return out


def gimmick_of(sheet: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The hero's gimmick id and what it has grown into between fights."""
    from app.play.cards import gimmicks as gm

    gid = gm.of_sheet(sheet)
    return gid, ((sheet.get("gimmick_growth") or {}).get(gid) or {}) if gid else {}


def record(sheet: dict[str, Any]) -> dict[str, Any]:
    """The sheet's deck record (created empty when missing)."""
    rec = sheet.setdefault("deck", {})
    rec.setdefault("earned", [])
    rec.setdefault("left_out", [])
    return rec


def collection(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """Every card the hero has."""
    rec = sheet.get("deck") or {}
    removed = set(rec.get("removed") or [])
    upgraded = set(rec.get("upgraded") or [])
    from app.play.cards import abilities as cab

    earned = [
        algn.tag(cab.apply(cat.upgrade(copy.deepcopy(c)) if c.get("id") in upgraded else copy.deepcopy(c), sheet))
        for c in rec.get("earned") or []
        if c.get("id") not in removed
    ]
    return given(sheet) + earned


def build_deck(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """The active deck: the collection less what the hero left out, at most MAX_DECK cards.
    If leaving cards out would drop it below MIN_DECK, the left-out cards come back first."""
    cards = collection(sheet)
    out = set((sheet.get("deck") or {}).get("left_out") or [])
    active = [c for c in cards if c.get("id") not in out]
    if len(active) < MIN_DECK:
        back = [c for c in cards if c.get("id") in out]
        active += back[: MIN_DECK - len(active)]
    return active[:MAX_DECK]


def passives(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """The passives the hero's gear gives, Ward and Guard sized to their HP like cards."""
    factor = defense_factor(sheet)
    out = []
    from app.play import artifacts, relics
    from app.play.cards import feats

    for p in [*gear.passives_of(sheet), *relics.passives(sheet), *artifacts.passives(sheet)]:
        if p["kind"] in ("ward_start", "guard_first") and abs(factor - 1) >= 0.01:
            p = {**p, "n": max(1, round(p["n"] * factor))}
        out.append({**p, "text": gear.passive_text(p)})
    for f in feats.of(sheet):
        if f["kind"] == "fight":
            out.append({"kind": "feat", "n": f["n"], "def": f["def"], "source": f["source"], "text": f"{f['name']}: {f['text']}"})
    return out


# Card power: the average card in the active deck (with the gear's passives counted as
# cards), as a share of a level 1 hero's average card. A new hero is about 100.
CP_UNIT = 7.5  # average card value (passives counted) of a new hero's deck, measured over the roles
# A card that spends a slot or pool points counts mostly at the strength it has once they're
# gone: card power says what a deck does fight after fight (a grind spot's run), and the
# balance pass found spell-heavy decks running dry long before their full-strength card
# power said they would.
SPEND_SHARE = 0.25


def _cp_value(c: dict[str, Any], level: int, factor: float) -> float:
    v = cat.value(c, level)
    if any(e["do"] in cat.DEFENSIVE for e in c["effects"]):
        v = cat.value(cat.scale_defense(cat.copy_card(c), 1 / factor), level)
    return max(0.0, v)


CP_WEIGHTS = (1.5, 1.0, 0.5)  # best third, middle third, weakest third of a deck


def _weighted(values: list[float]) -> float:
    """A deck's average card value, leaning toward its best cards: you play your best
    draws and hold the rest, so the strongest third counts three times the weakest."""
    if not values:
        return 0.0
    ranked = sorted(values, reverse=True)
    n = len(ranked)
    weights = [CP_WEIGHTS[min(2, i * 3 // n)] for i in range(n)]
    return sum(v * w for v, w in zip(ranked, weights)) / sum(weights)


def card_power(sheet: dict[str, Any]) -> int:
    deck = build_deck(sheet)
    if not deck:
        return 0
    level = int(sheet.get("level", 1))
    factor = defense_factor(sheet) or 1.0
    values = []
    for c in deck:
        v = _cp_value(c, level, factor)
        if c.get("spend") and c.get("fallback") is not None:
            dry = {**cat.copy_card(c), "effects": c["fallback"], "spend": None, "tier": 0}
            v = SPEND_SHARE * v + (1 - SPEND_SHARE) * _cp_value(dry, level, factor)
        values.append(v)
    total = _weighted(values) * len(deck)
    for p in passives(sheet):
        if p["kind"] == "feat":
            total += feats.value({"kind": "fight", "def": p["def"], "n": p["n"]})
            continue
        n = p["n"] / factor if p["kind"] in ("ward_start", "guard_first") else p["n"]
        total += gear.passive_value({**p, "n": n}, level)
    return round(100 * total / len(deck) / CP_UNIT)


def power_of(sheet: dict[str, Any] | None) -> int | None:
    """Card power for lists and sheets; None for a sheet that can't build a deck."""
    if not sheet or not sheet.get("abilities"):
        return None
    try:
        return card_power(sheet)
    except (KeyError, TypeError, ValueError):
        return None


def deck_view(sheet: dict[str, Any], status_defs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The hero's cards for the character sheet: each with its rules text and whether it's in
    the active deck, plus the belt. ``status_defs``: the world's invented statuses, which
    stand in for the game's own on the cards (as they will in a fight)."""
    from app.play.cards import statuses as st

    defs = st.as_defs(status_defs)
    active = {c["id"] for c in build_deck(sheet)}
    cards = []
    for c in collection(sheet):
        c = st.localize_card(c, defs)
        cards.append({**c, "text": cat.card_text(c), "active": c["id"] in active})
    return {
        "cards": cards,
        "active": len(active),
        "min": MIN_DECK,
        "max": MAX_DECK,
        "belt": belt(sheet),
        "hp": int(sheet["hp"]) * card_factor(sheet),
        "max_hp": int(sheet["max_hp"]) * card_factor(sheet),
        "actions": eng.ACTIONS,
        "hand": eng.HAND_SIZE,
        "row": "back" if (sheet.get("class_role") or "martial") in BACK_ROW_ROLES else "front",
        "passives": passives(sheet),
        "card_power": card_power(sheet),
        "lingering": list((sheet.get("lingering") or {}).values()),
        "gimmick": gimmick_info(sheet),
    }


def gimmick_info(sheet: dict[str, Any]) -> dict[str, Any] | None:
    """The hero's gimmick for the deck screen: what it does, what it has grown into, and
    the gimmicks the player may switch to (out of a fight)."""
    from app.play.cards import gimmicks as gm

    gid = gm.of_sheet(sheet)
    g = gm.get(gid)
    choices = [{"id": x.id, "name": x.name, "blurb": x.blurb} for x in gm.REGISTRY.values()]
    if not g:
        return {"id": None, "choices": choices, "chosen": sheet.get("gimmick")}
    return {
        "id": g.id, "name": g.name, "resource": gm.word_of(sheet, gid), "blurb": g.blurb, "lanes": g.lanes,
        "class_lanes": gm.lanes_of(sheet, gid), "twist": (lambda t: {"id": t, "text": g.twists[t]} if t else None)(gm.twist_of(sheet, gid)), "how": gm.how_it_plays(gid, sheet.get("class") if (sheet.get("class") or {}).get("gimmick") == gid else None),
        "growth": g.describe_growth(sheet), "choices": choices, "chosen": sheet.get("gimmick"),
    }  # fmt: skip


def belt(sheet: dict[str, Any], size: int = 3) -> list[dict[str, Any]]:
    """Up to three healing items, the best first, healing their average on the card scale."""
    from app.rules.items import average

    items = [
        i
        for i in sheet.get("inventory") or []
        if i.get("kind") == "consumable" and i.get("heal")
    ]
    out: list[dict[str, Any]] = []
    for i in sorted(items, key=lambda i: -average(i["heal"])):
        for _ in range(int(i.get("qty", 1))):
            if len(out) < size:
                out.append(
                    {
                        "item_id": i["id"],
                        "name": i["name"],
                        "heal": round(average(i["heal"]) * CARD_HP_SCALE),
                    }
                )
    return out


def fighter(
    sheet: dict[str, Any], uid: str = "pc", controlled: str = "player"
) -> dict[str, Any]:
    """A party fighter for a card fight, from a character sheet."""
    from app.play.cards import abilities as cab
    from app.play.cards import gimmicks as gm

    role = sheet.get("class_role") or "martial"
    gid, grown = gimmick_of(sheet)
    h = eng.hero(
        sheet["name"],
        int(sheet["hp"]) * card_factor(sheet),
        int(sheet["max_hp"]) * card_factor(sheet),
        build_deck(sheet),
        uid=uid,
        row="back" if role in BACK_ROW_ROLES else "front",
        controlled=controlled,
        character_id=sheet.get("id"),
        role=role,
        level=int(sheet.get("level", 1)),
        resources=abl.fresh_focus(sheet.get("resources") or {}),  # Focus fills for every fight
        belt=belt(sheet),
        passives=passives(sheet),
        gimmick=gid or None,
        growth=grown,
        stats=cab.stats(sheet),
    )
    if h.get("gimmick"):
        h["gimmick"]["word"] = gm.word_of(sheet, gid)  # the class's own name for its resource
        h["gimmick"]["twist"] = gm.twist_of(sheet, gid)  # what the hero's subclass does to it
    return h


HELPER_HP_SHARE = 1.5  # a faction's sworn blade: a sturdy standard foe's HP, half again


def helper(name: str, level: int, uid: str = "help1") -> dict[str, Any]:
    """Someone a friendly faction sent: a soldier with a longsword and a chain shirt, played
    by the game like a companion."""
    from app.play.cards import foes as foe_
    from app.rules import items as itm

    hp = round(foe_.FOE_STATS["standard"]["hp"] * cat.power(level) * HELPER_HP_SHARE)
    deck = cat.starter_deck(
        "martial", itm.make_item("longsword"), itm.make_item("chain_shirt"), None, [], level, mod=2
    )
    h = eng.hero(name, hp, hp, deck, uid=uid, row="front", controlled="ai", role="martial", level=level)
    h["helper"] = True
    return h


def convert(sheet: dict[str, Any]) -> bool:
    """Move a hero (or companion) to card fights: HP onto the card scale, keeping the same share
    of health, and an empty deck record. Safe to call again. Returns True if HP changed."""
    from app.rules.character import set_hp_scale

    record(sheet)
    return set_hp_scale(sheet, CARD_HP_SCALE)
