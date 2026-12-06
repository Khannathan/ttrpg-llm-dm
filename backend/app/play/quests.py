"""Quests and the people the player meets.

The DM offers a quest in its normal turn (a title, a giver, 1-3 steps and a size) and
reports progress by step number. Everything else is code: the player accepts or
declines in the quest log without a model call, the reward is set from the quest's size
and the hero's level, and finishing pays out XP, gold and the giver's good opinion.

People the DM names for the first time become NPCs with a codex entry, so a quest giver
invented mid-scene is remembered, can be matched for reputation, and shows up in the
codex like any generated character.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from app.play import reputation as rep_
from app.play.dm import NewPerson, QuestOffer, QuestUpdate, RepChange
from app.storage.world_store import WorldStore
from app.worldgen.pipeline import NameMatcher

MAX_ACTIVE = 4  # keeps the DM's quest brief short
XP_PER_LEVEL = {"small": 75, "medium": 150, "large": 300}
GOLD_PER_LEVEL = {"small": 15, "medium": 40, "large": 100}
GIVER_THANKS = {"small": 1, "medium": 2, "large": 3}  # RepChange steps on completion
GIVER_KINDS = ("npc", "faction", "settlement")


def reward(size: str, level: int) -> dict[str, int]:
    size = size if size in XP_PER_LEVEL else "small"
    level = max(1, int(level))
    return {"xp": XP_PER_LEVEL[size] * level, "gold": GOLD_PER_LEVEL[size] * level}


def all_quests(store: WorldStore) -> list[dict[str, Any]]:
    return list(store.get_meta("quests") or [])


def _save(store: WorldStore, quests: list[dict[str, Any]]) -> None:
    store.set_meta("quests", quests)


def active(store: WorldStore) -> list[dict[str, Any]]:
    return [q for q in all_quests(store) if q["status"] == "active"]


def _day(store: WorldStore) -> int:
    return int((store.get_meta("clock") or {}).get("day", 1))


def _match(store: WorldStore, name: str, kinds: tuple[str, ...]) -> dict[str, Any] | None:
    entities = [e for k in kinds for e in store.list_entities(k)]
    entity_id = NameMatcher({e["name"]: e["id"] for e in entities}).match(name)
    return next((e for e in entities if e["id"] == entity_id), None) if entity_id else None


# ---- people met in play -------------------------------------------------------------


def meet_people(
    store: WorldStore, people: list[NewPerson], settlement_id: str | None, turn: int
) -> list[str]:
    """Add people the DM named for the first time as NPCs with a discovered codex entry."""
    met = []
    known = {e["name"].lower() for k in GIVER_KINDS for e in store.list_entities(k)}
    place = store.get_entity(settlement_id) if settlement_id else None
    for p in people[:2]:
        name = p.name.strip()
        if len(name) < 2 or name.lower() in known or _match(store, name, ("npc",)):
            continue
        known.add(name.lower())
        data = {
            "occupation": p.role.strip() or "stranger",
            "settlement_id": settlement_id,
            "appearance": p.description.strip(),
            "personality": "",
            "met_in_play": True,
            "met_day": _day(store),
        }
        entity_id = store.put_entity("npc", name, data)
        where = f" in {place['name']}" if place else " on the road"
        body = f"**{data['occupation'].capitalize()}**, met{where} on day {data['met_day']}."
        if data["appearance"]:
            body += f"\n\n{data['appearance']}"
        store.add_lore(name, "npc", body, source="play", entity_id=entity_id, discovered=True)
        met.append(name)
    if met:
        store.add_message("discovery", "New in your codex: " + ", ".join(met), {"names": met, "met": True}, turn)
    return met


# ---- offers ------------------------------------------------------------------------


def offer(store: WorldStore, o: QuestOffer, level: int, turn: int) -> dict[str, Any] | None:
    """Put a quest on the table. One offer waits at a time; a newer one replaces it."""
    title = o.title.strip()
    steps = [s.strip() for s in o.objectives if s.strip()][:3]
    if not title or not steps:
        return None
    quests = all_quests(store)
    if any(q["title"].lower() == title.lower() and q["status"] in ("active", "offered") for q in quests):
        return None
    quests = [q for q in quests if q["status"] != "offered"]
    giver = _match(store, o.giver, GIVER_KINDS)
    size = o.size.value if hasattr(o.size, "value") else str(o.size)
    quest = {
        "id": f"quest:{uuid.uuid4().hex[:8]}",
        "title": title,
        "giver": giver["name"] if giver else o.giver.strip(),
        "giver_id": giver["id"] if giver else None,
        "summary": o.summary.strip(),
        "objectives": [{"text": s, "done": False} for s in steps],
        "size": size if size in XP_PER_LEVEL else "small",
        "reward": reward(size, level),
        "status": "offered",
        "day_offered": _day(store),
        "day_closed": None,
        "updated": time.time(),
    }
    quests.append(quest)
    _save(store, quests)
    store.add_message(
        "quest",
        f"{quest['giver']} offers a quest: {title}. Accept or decline it in your quest log.",
        {"event": "offered", "quest": quest},
        turn,
    )
    return quest


def _find(quests: list[dict[str, Any]], quest_id: str) -> dict[str, Any]:
    q = next((q for q in quests if q["id"] == quest_id), None)
    if q is None:
        raise ValueError("No such quest")
    return q


def accept(store: WorldStore, quest_id: str, turn: int) -> dict[str, Any]:
    quests = all_quests(store)
    q = _find(quests, quest_id)
    if q["status"] != "offered":
        raise ValueError("That quest isn't on offer")
    if sum(x["status"] == "active" for x in quests) >= MAX_ACTIVE:
        raise ValueError(f"You already have {MAX_ACTIVE} quests under way. Finish or abandon one first.")
    q["status"] = "active"
    q["updated"] = time.time()
    _save(store, quests)
    store.add_message("quest", f"Quest accepted: {q['title']}.", {"event": "accepted", "quest": q}, turn)
    return q


def decline(store: WorldStore, quest_id: str, turn: int) -> dict[str, Any]:
    quests = all_quests(store)
    q = _find(quests, quest_id)
    if q["status"] != "offered":
        raise ValueError("That quest isn't on offer")
    quests.remove(q)
    _save(store, quests)
    store.add_message("quest", f"You turn down {q['giver']}'s request: {q['title']}.", {"event": "declined", "quest": q}, turn)
    return q


def abandon(store: WorldStore, quest_id: str, turn: int) -> dict[str, Any]:
    quests = all_quests(store)
    q = _find(quests, quest_id)
    if q["status"] != "active":
        raise ValueError("That quest isn't under way")
    q["status"] = "abandoned"
    q["day_closed"] = _day(store)
    _save(store, quests)
    store.add_message("quest", f"Quest abandoned: {q['title']}.", {"event": "abandoned", "quest": q}, turn)
    return q


# ---- progress ------------------------------------------------------------------------


def apply_updates(
    store: WorldStore,
    updates: list[QuestUpdate],
    character: dict[str, Any],
    party: list[dict[str, Any]],
    turn: int,
) -> list[dict[str, Any]]:
    """Tick off steps and settle finished quests. Returns the quests that closed."""
    if not updates:
        return []
    quests = all_quests(store)
    live = [q for q in quests if q["status"] == "active"]
    matcher = NameMatcher({q["title"]: q["id"] for q in live})
    closed = []
    for u in updates[:2]:
        quest_id = matcher.match(u.quest)
        q = next((x for x in live if x["id"] == quest_id), None)
        if q is None or q["status"] != "active":
            continue
        outcome = u.outcome.value if hasattr(u.outcome, "value") else str(u.outcome)
        steps = q["objectives"]
        if 1 <= u.step <= len(steps) and not steps[u.step - 1]["done"]:
            steps[u.step - 1]["done"] = True
            if outcome == "step_done":
                store.add_message(
                    "quest",
                    f"{q['title']}: {steps[u.step - 1]['text']} (done).",
                    {"event": "step", "quest": q, "step": u.step},
                    turn,
                )
        if outcome == "step_done" and all(s["done"] for s in steps):
            outcome = "completed"  # the last step finishes the quest
        if outcome == "completed":
            _complete(store, q, character, party, turn)
            closed.append(q)
        elif outcome == "failed":
            q["status"] = "failed"
            q["day_closed"] = _day(store)
            store.add_message("quest", f"Quest failed: {q['title']}.", {"event": "failed", "quest": q}, turn)
            closed.append(q)
        q["updated"] = time.time()
    _save(store, quests)
    return closed


def _complete(
    store: WorldStore, q: dict[str, Any], character: dict[str, Any], party: list[dict[str, Any]], turn: int
) -> None:
    for s in q["objectives"]:
        s["done"] = True
    q["status"] = "completed"
    q["day_closed"] = _day(store)
    xp, gold = q["reward"]["xp"], q["reward"]["gold"]
    character["xp"] = int(character.get("xp", 0)) + xp
    character["gold"] = int(character.get("gold", 0)) + gold
    for ally in party:  # companions share the experience, not the purse
        ally["xp"] = int(ally.get("xp", 0)) + xp
    store.add_message(
        "quest",
        f"Quest complete: {q['title']}. You gain {xp} XP and {gold} gold.",
        {"event": "completed", "quest": q},
        turn,
    )
    if q.get("giver_id"):
        thanks = GIVER_THANKS.get(q["size"], 1)
        change = RepChange(who=q["giver"], change=thanks, reason=f"finished {q['title']}"[:80])
        rep_.apply_changes(store, [change], _day(store))


# ---- the DM's brief ------------------------------------------------------------------


def brief(store: WorldStore) -> str:
    live = active(store)
    if not live:
        return ""
    lines = []
    for q in live:
        steps = "; ".join(f"{i}. {s['text']}{' (done)' if s['done'] else ''}" for i, s in enumerate(q["objectives"], 1))
        lines.append(f"- {q['title']} (for {q['giver']}): {steps}")
    return "ACTIVE QUESTS:\n" + "\n".join(lines)
