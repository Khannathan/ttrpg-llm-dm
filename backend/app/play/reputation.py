"""Reputation: how much people, factions and towns like you, and how well known you are.

Two numbers per NPC, faction and settlement, kept by the code:
- affinity, -100..100: how they feel about you;
- notoriety, 0..100: how much they've heard of you, for good or ill.

The DM reports who a scene affected and by how much (-3..3); the code scales it, lets
it ripple (what you do to a guild member, the guild hears about; what you do in a town,
the town remembers), and turns standing into consequences: shop prices and refusals,
hostile towns, and who is willing to travel with you.

Standings start from the world: a faction's attitude to outsiders sets its starting
affinity, towns start from their ruling faction, and people from their faction.
"""

from __future__ import annotations

from typing import Any

from app.rules import levels as lv
from app.storage.world_store import WorldStore
from app.worldgen.pipeline import NameMatcher

KINDS = ("npc", "faction", "settlement")
STEP = 4  # each point the DM gives moves affinity this much
NOTORIETY_STEP = 2
RIPPLE = 0.5  # share of an NPC's change their faction and town feel
START = {"hostile": -35, "wary": -10, "neutral": 0, "friendly": 15}
TIERS = [
    (60, "revered"),
    (30, "trusted"),
    (10, "friendly"),
    (-9, "neutral"),
    (-29, "unfriendly"),
    (-59, "hostile"),
]
FAME = [(60, "famous"), (30, "well known"), (10, "noticed")]
REFUSE_TRADE_AT = -60  # shops won't deal with you
HOSTILE_AT = -60  # the town's guards may attack
NO_RECRUITS_AT = -30  # no one here will join you
HISTORY = 5


def tier(affinity: int) -> str:
    for floor, label in TIERS:
        if affinity >= floor:
            return label
    return "hated"


def fame(notoriety: int) -> str:
    for floor, label in FAME:
        if notoriety >= floor:
            return label
    return "unknown"


def _initial(store: WorldStore, entity: dict[str, Any]) -> int:
    d = entity["data"]
    if entity["kind"] == "faction":
        return START.get(d.get("attitude_to_outsiders", "neutral"), 0)
    faction_id = (
        d.get("ruling_faction_id")
        if entity["kind"] == "settlement"
        else d.get("faction_id")
    )
    if faction_id:
        faction = store.get_entity(faction_id)
        if faction:
            return (
                START.get(faction["data"].get("attitude_to_outsiders", "neutral"), 0)
                // 2
            )
    return 0


def _book(store: WorldStore) -> dict[str, Any]:
    return store.get_meta("reputation") or {}


def standing(
    store: WorldStore, entity_id: str, book: dict[str, Any] | None = None
) -> dict[str, Any]:
    book = _book(store) if book is None else book
    if entity_id in book:
        return book[entity_id]
    entity = store.get_entity(entity_id)
    if not entity:
        return {"affinity": 0, "notoriety": 0, "history": []}
    return {"affinity": _initial(store, entity), "notoriety": 0, "history": []}


def _bump(
    store: WorldStore,
    book: dict[str, Any],
    entity_id: str,
    change: float,
    note: str,
    day: int,
) -> int:
    s = dict(standing(store, entity_id, book))
    before = s["affinity"]
    s["affinity"] = max(-100, min(100, round(before + change)))
    s["notoriety"] = max(
        0, min(100, s["notoriety"] + round(abs(change) / STEP * NOTORIETY_STEP))
    )
    if s["affinity"] != before:
        s["history"] = [
            *s.get("history", []),
            {"day": day, "change": s["affinity"] - before, "note": note},
        ][-HISTORY:]
    book[entity_id] = s
    return s["affinity"] - before


def apply_changes(
    store: WorldStore, changes: list[Any], day: int
) -> list[dict[str, Any]]:
    """Apply the DM's reputation changes. Returns what moved, for the play log."""
    entities = [e for k in KINDS for e in store.list_entities(k)]
    matcher = NameMatcher({e["name"]: e["id"] for e in entities})
    by_id = {e["id"]: e for e in entities}
    book = _book(store)
    out = []
    seen: set[str] = set()
    for ch in changes[:3]:
        entity_id = matcher.match(ch.who)
        if not entity_id or entity_id in seen or not ch.change:
            continue
        seen.add(entity_id)
        e = by_id[entity_id]
        note = ch.reason.strip() or "something you did"
        moved = _bump(store, book, entity_id, ch.change * STEP, note, day)
        out.append(
            {
                "id": entity_id,
                "name": e["name"],
                "kind": e["kind"],
                "change": moved,
                "reason": note,
            }
        )
        # Word spreads: to their faction and their home town, and from a town to its rulers.
        ripples = []
        if e["kind"] == "npc":
            ripples = [e["data"].get("faction_id"), e["data"].get("settlement_id")]
        elif e["kind"] == "settlement":
            ripples = [e["data"].get("ruling_faction_id")]
        for rid in ripples:
            if rid and rid in by_id and rid not in seen:
                _bump(
                    store, book, rid, ch.change * STEP * RIPPLE, f"word of {note}", day
                )
    store.set_meta("reputation", book)
    return out


def all_standings(store: WorldStore) -> list[dict[str, Any]]:
    """Everyone the player has a standing with that differs from indifference, plus known factions."""
    book = _book(store)
    discovered = {l["entity_id"] for l in store.list_lore() if l["entity_id"]}
    rows = []
    for kind in KINDS:
        for e in store.list_entities(kind):
            if e["id"] not in book and (e["id"] not in discovered or kind == "npc"):
                continue
            s = standing(store, e["id"], book)
            rows.append(
                {
                    "id": e["id"],
                    "name": e["name"],
                    "kind": kind,
                    "affinity": s["affinity"],
                    "tier": tier(s["affinity"]),
                    "notoriety": s["notoriety"],
                    "fame": fame(s["notoriety"]),
                    "history": s.get("history", []),
                }
            )
    rows.sort(key=lambda r: (KINDS.index(r["kind"]), -abs(r["affinity"]), r["name"]))
    return rows


# ---- consequences -----------------------------------------------------------------------


def town_standing(store: WorldStore, settlement: dict[str, Any]) -> int:
    """How a town treats you: its own view, pulled toward its rulers'."""
    own = standing(store, settlement["id"])["affinity"]
    ruler = settlement["data"].get("ruling_faction_id")
    if ruler:
        return round(own * 0.7 + standing(store, ruler)["affinity"] * 0.3)
    return own


def price_factor(affinity: int) -> float:
    """Friends pay less, enemies more: from x1.25 at -100 to x0.75 at +100."""
    return round(1 - affinity / 400, 3)


def local_brief(
    store: WorldStore, settlement: dict[str, Any] | None, npc_ids: list[str]
) -> str:
    """What the DM needs to know about how people here see the player."""
    lines = []
    if settlement:
        a = town_standing(store, settlement)
        mood = tier(a)
        extra = ""
        if a <= HOSTILE_AT:
            extra = " The town is hostile: guards may try to arrest or drive off the player, shops refuse them."
        elif a <= NO_RECRUITS_AT:
            extra = " People are cold and suspicious; few will help."
        elif a >= 30:
            extra = " People greet the player warmly and may offer help or favours."
        lines.append(f"{settlement['name']} sees the player as {mood} ({a}).{extra}")
        ruler = settlement["data"].get("ruling_faction_id")
        if ruler:
            f = store.get_entity(ruler)
            if f:
                lines.append(
                    f"{f['name']} (rulers here): {tier(standing(store, ruler)['affinity'])}."
                )
    book = _book(store)
    for nid in npc_ids:
        if nid in book:
            n = store.get_entity(nid)
            if n:
                s = book[nid]
                last = s["history"][-1]["note"] if s.get("history") else ""
                lines.append(
                    f"{n['name']}: {tier(s['affinity'])} ({s['affinity']})"
                    + (f", after {last}" if last else "")
                )
    notoriety = max((s["notoriety"] for s in book.values()), default=0)
    if notoriety >= 10:
        lines.append(f"The player is {fame(notoriety)} in these lands.")
    ranks = standing_brief(store)
    if ranks:
        lines.append(ranks)
    return "STANDING:\n" + "\n".join(lines) if lines else ""


# ---- what standing earns or costs you (version 2) -----------------------------------------

TITLES = [(85, "Champion of"), (60, "Sworn ally of"), (30, "Friend of")]
ALLY_AT = 60  # a faction sends help in your fights
ALLY_ODDS = 0.25
WANTED_AT = -60  # a faction or town that hates you puts a price on your head
BOUNTY_ODDS = 0.25  # per journey, while wanted
GATES_SHUT_AT = -60  # a town that hates you won't let you in
GUARDS_AT = -80  # guards attack on sight
NO_QUESTS_AT = -30  # people who dislike you don't ask you for help
FAVOURED_AT = 30  # shops show you their better wares
FINE_RELIEF = 40  # a fine moves affinity this far toward neutral
FINE_COOLDOWN = 7  # days between fines to the same people
FINE_BASE = 2  # gold per point of ill will, per two levels


def title_for(affinity: int) -> str | None:
    for floor, label in TITLES:
        if affinity >= floor:
            return label
    return None


def titles(store: WorldStore) -> list[dict[str, Any]]:
    """Ranks the player holds with factions that think well of them."""
    book = _book(store)
    out = []
    for f in store.list_entities("faction"):
        if f["id"] not in book:
            continue
        a = book[f["id"]]["affinity"]
        label = title_for(a)
        if label:
            out.append({"id": f["id"], "faction": f["name"], "title": f"{label} {f['name']}", "affinity": a})
    return sorted(out, key=lambda t: -t["affinity"])


def allies(store: WorldStore) -> list[dict[str, Any]]:
    """Factions that will send someone to fight beside the player."""
    return [t for t in titles(store) if t["affinity"] >= ALLY_AT]


def wanted_by(store: WorldStore) -> list[dict[str, Any]]:
    """Factions and towns that hate the player enough to hunt them."""
    book = _book(store)
    out = []
    for kind in ("faction", "settlement"):
        for e in store.list_entities(kind):
            if e["id"] in book and book[e["id"]]["affinity"] <= WANTED_AT:
                out.append({"id": e["id"], "name": e["name"], "kind": kind, "affinity": book[e["id"]]["affinity"]})
    return sorted(out, key=lambda w: w["affinity"])


def fine_cost(affinity: int, level: int) -> int:
    return max(10, -affinity * FINE_BASE * max(1, (lv.rank(level) + 1) // 2))


def fine_terms(store: WorldStore, entity_id: str, level: int, day: int) -> dict[str, Any] | None:
    """What it would take to buy back some goodwill, or None if a fine doesn't apply."""
    entity = store.get_entity(entity_id)
    if not entity or entity["kind"] not in ("faction", "settlement"):
        return None
    s = standing(store, entity_id)
    if s["affinity"] >= 0:
        return None
    last = int(s.get("fined_day", -FINE_COOLDOWN))
    return {
        "cost": fine_cost(s["affinity"], level),
        "after": min(0, s["affinity"] + FINE_RELIEF),
        "ready": day - last >= FINE_COOLDOWN,
        "next_day": last + FINE_COOLDOWN,
    }


def pay_fine(store: WorldStore, entity_id: str, level: int, day: int) -> dict[str, Any]:
    terms = fine_terms(store, entity_id, level, day)
    if terms is None:
        raise ValueError("They don't hold anything against you that gold can settle")
    if not terms["ready"]:
        raise ValueError(f"You paid them recently. They'll hear you out again on day {terms['next_day']}.")
    book = _book(store)
    _bump(store, book, entity_id, terms["after"] - standing(store, entity_id, book)["affinity"], "paid a fine", day)
    book[entity_id]["fined_day"] = day
    store.set_meta("reputation", book)
    return terms


def standing_brief(store: WorldStore) -> str:
    """Titles and bounties, for the DM: people treat a Champion and a wanted outlaw differently."""
    lines = [f"The player is {t['title']}." for t in titles(store)[:3]]
    wanted = wanted_by(store)[:3]
    if wanted:
        lines.append("Wanted by: " + ", ".join(w["name"] for w in wanted) + ". Their people may try to seize the player.")
    return " ".join(lines)
