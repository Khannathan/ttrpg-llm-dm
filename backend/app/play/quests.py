"""Quests and the people the player meets.

The DM offers a quest in its normal turn (a title, a giver, 1-3 steps and a size). Each
step has a kind: go to a place, defeat foes at a place, deliver something to someone,
speak with someone, or other. The game ticks the first four itself when the hero arrives,
wins a fight there, or names the person while in their town (see :func:`track`); the DM
reports progress only on the others, by step number. Everything else is code: the player accepts or
declines in the quest log without a model call, the reward is set from the quest's size
and the hero's level, and finishing pays out XP, gold and the giver's good opinion.

People the DM names for the first time become NPCs with a codex entry, so a quest giver
invented mid-scene is remembered, can be matched for reputation, and shows up in the
codex like any generated character.
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

from app.play import companion as comp
from app.play import reputation as rep_
from app.rules import items as itm
from app.rules import levels as lv
from app.play.dm import NewPerson, QuestOffer, QuestStep, QuestUpdate, RepChange
from app.storage.world_store import WorldStore
from app.worldgen.pipeline import NameMatcher

MAX_ACTIVE = 4  # keeps the DM's quest brief short
XP_PER_LEVEL = {"small": 75, "medium": 150, "large": 300}
GOLD_PER_LEVEL = {"small": 15, "medium": 40, "large": 100}
GIVER_THANKS = {"small": 1, "medium": 2, "large": 3}  # RepChange steps on completion
GIVER_KINDS = ("npc", "faction", "settlement")


def reward(size: str, level: int) -> dict[str, int]:
    size = size if size in XP_PER_LEVEL else "small"
    s = lv.span(level)  # grows a little every level, a rank's worth every five
    return {"xp": round(XP_PER_LEVEL[size] * s), "gold": round(GOLD_PER_LEVEL[size] * s)}


def all_quests(store: WorldStore) -> list[dict[str, Any]]:
    return store.list_quests()


def _save(store: WorldStore, quests: list[dict[str, Any]]) -> None:
    store.save_quests(quests)


def active(store: WorldStore) -> list[dict[str, Any]]:
    return [q for q in all_quests(store) if q["status"] == "active"]


def visible(store: WorldStore) -> list[dict[str, Any]]:
    """What the quest log shows: a companion's quest stays hidden until they bring it up."""
    return [q for q in all_quests(store) if q["status"] != "hidden"]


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
    title = o.title.strip().rstrip(".")
    steps = [s for s in o.objectives if s.text.strip()][:3]
    if not title or not steps:
        return None
    quests = all_quests(store)
    if any(q["title"].lower() == title.lower() and q["status"] in ("active", "offered") for q in quests):
        return None
    quests = [q for q in quests if q["status"] != "offered"]
    giver = _match(store, o.giver, GIVER_KINDS)
    if giver and rep_.standing(store, giver["id"])["affinity"] <= rep_.NO_QUESTS_AT:
        store.log_event("quest_withheld", {"giver": giver["name"], "title": title})
        return None  # people who dislike the player don't ask them for help
    size = o.size.value if hasattr(o.size, "value") else str(o.size)
    marker = locate(store, getattr(o, "where", "") or "") or giver_marker(store, giver)
    quest = {
        "id": f"quest:{uuid.uuid4().hex[:8]}",
        "title": title,
        "giver": giver["name"] if giver else o.giver.strip(),
        "giver_id": giver["id"] if giver else None,
        "summary": o.summary.strip(),
        "objectives": [make_step(store, s, marker if (marker or {}).get("source") == "dm" else None) for s in steps],
        "size": size if size in XP_PER_LEVEL else "small",
        "reward": reward(size, level),
        "status": "offered",
        "marker": marker,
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
    if sum(x["status"] == "active" and not x.get("companion_id") for x in quests) >= MAX_ACTIVE:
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


# ---- companions' personal quests ----------------------------------------------------


def add_personal(store: WorldStore, companion: dict[str, Any], level: int) -> dict[str, Any]:
    """A companion's own quest, hidden until a camp scene brings it up."""
    pq = comp.personal_quest(companion)
    quests = [q for q in all_quests(store) if q.get("companion_id") != companion["id"]]
    quest = {
        "id": f"quest:{uuid.uuid4().hex[:8]}",
        "title": pq["title"].strip().rstrip("."),
        "giver": companion["name"],
        "giver_id": None,
        "companion_id": companion["id"],
        "summary": companion["companion"]["goal"],
        "objectives": [{"text": s, "done": False} for s in pq["steps"]],
        "size": "medium",
        "reward": reward("medium", level),
        "keepsake": pq["keepsake"],
        "status": "hidden",
        "day_offered": _day(store),
        "day_closed": None,
        "updated": time.time(),
    }
    quests.append(quest)
    _save(store, quests)
    return quest


def personal_of(store: WorldStore, companion_id: str) -> dict[str, Any] | None:
    return next((q for q in all_quests(store) if q.get("companion_id") == companion_id), None)


def reveal(store: WorldStore, companion_id: str, turn: int) -> dict[str, Any] | None:
    quests = all_quests(store)
    q = next((x for x in quests if x.get("companion_id") == companion_id and x["status"] == "hidden"), None)
    if q is None:
        return None
    q["status"] = "active"
    q["updated"] = time.time()
    _save(store, quests)
    store.add_message(
        "quest",
        f"{q['giver']} asks for your help: {q['title']}. It's in your quest log.",
        {"event": "accepted", "quest": q},
        turn,
    )
    return q


def drop_personal(store: WorldStore, companion_id: str, turn: int) -> None:
    """A companion who leaves takes their quest with them."""
    quests = all_quests(store)
    for q in quests:
        if q.get("companion_id") == companion_id and q["status"] in ("hidden", "active"):
            shown = q["status"] == "active"
            q["status"] = "abandoned"
            q["day_closed"] = _day(store)
            if shown:
                store.add_message("quest", f"Quest abandoned: {q['title']}.", {"event": "abandoned", "quest": q}, turn)
    _save(store, quests)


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
    from app.play import approval as apv

    judges = [a for a in party if a.get("companion", {}).get("status") == "active" and a["id"] != q.get("companion_id")]
    moved = apv.record(judges, "quest", _day(store))  # their own quest pays them below
    if apv.line(moved, f"{q['title']} is done"):
        store.add_message("companion_mood", apv.line(moved, f"{q['title']} is done"), {"deed": "quest", "changes": moved}, turn)
    for m in moved:
        if m["leave"]:
            store.add_message("companion_left", f"{m['name']} has had enough and leaves the party.", {"id": m["id"]}, turn)
    gift = ""
    if q.get("companion_id"):
        friend = next((a for a in party if a["id"] == q["companion_id"]), None)
        if friend:
            c = friend["companion"]
            c["approval"] = min(100, c["approval"] + comp.QUEST_APPROVAL)
            c["warned"] = False
        k = q.get("keepsake")
        if k and k.get("base") in itm.BASES:
            item = itm.make_item(
                k["base"], k.get("name"), "rare", k.get("description", ""), source=q["giver"],
                level=int(character.get("level", 1)),
            )
            itm.add_item(character, item)
            gift = f" {q['giver']} gives you {item['name']}."
    if q.get("relic"):
        from app.play import relics as rel

        found = rel.quest_relic(store, q["relic"])
        rel.give_quest_relic(store, character, q["relic"])
        if found:
            gift += f" You claim {found['name']}: wear it in your relics."
    from app.play.cards import rewards as crw

    crw.offer(character, "quest")  # a 1-of-3 card reward
    from app.play import chronicle as chron

    chron.quest_done(store, q)
    gift += " Three cards wait on your deck screen: keep one."
    store.add_message(
        "quest",
        f"Quest complete: {q['title']}. You gain {xp} XP and {gold} gold.{gift}",
        {"event": "completed", "quest": q},
        turn,
    )
    from app.play import renown as ren

    ren.award(store, character, ren.QUEST.get(q.get("size", "small"), 20), f"finished {q['title']}", turn)
    if q.get("giver_id"):
        thanks = GIVER_THANKS.get(q["size"], 1)
        change = RepChange(who=q["giver"], change=thanks, reason=f"finished {q['title']}"[:80])
        rep_.apply_changes(store, [change], _day(store))


def place_step(store: WorldStore, kind: str, text: str, target: dict[str, Any]) -> dict[str, Any]:
    """A "go" or "defeat" step at a place the world knows, tracked by the game."""
    m = place_marker(store, target, "step")
    if not m:
        return {"text": text, "done": False, "kind": "other"}
    return {
        "text": text, "done": False, "kind": kind, "target": m["place"], "target_id": m["place_id"],
        "hex": m["hex"], "region": target["kind"] == "region",
    }


def start(
    store: WorldStore,
    *,
    title: str,
    giver: str,
    summary: str,
    steps: list[dict[str, Any]],
    size: str,
    level: int,
    turn: int,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Put a quest the game made straight into the log, under way."""
    quests = all_quests(store)
    if sum(q["status"] == "active" and not q.get("companion_id") for q in quests) >= MAX_ACTIVE:
        raise ValueError(f"You already have {MAX_ACTIVE} quests under way. Finish or abandon one first.")
    first = next((s for s in steps if s.get("hex")), None)
    quest = {
        "id": f"quest:{uuid.uuid4().hex[:8]}",
        "title": title,
        "giver": giver,
        "giver_id": None,
        "summary": summary,
        "objectives": steps,
        "size": size if size in XP_PER_LEVEL else "small",
        "reward": reward(size, level),
        "status": "active",
        "marker": {"place_id": first["target_id"], "place": first["target"], "hex": first["hex"], "source": "quest"} if first else None,
        "day_offered": _day(store),
        "day_closed": None,
        "updated": time.time(),
        **(extra or {}),
    }
    quests.append(quest)
    _save(store, quests)
    store.add_message("quest", f"Quest begun: {title}.", {"event": "accepted", "quest": quest}, turn)
    return quest


def finish(
    store: WorldStore, quest_id: str, character: dict[str, Any], party: list[dict[str, Any]], turn: int
) -> None:
    """Close a quest the game decided is done (a relic's guardian beaten)."""
    quests = all_quests(store)
    q = _find(quests, quest_id)
    if q["status"] == "active":
        _complete(store, q, character, party, turn)
        _save(store, quests)


# ---- steps the game follows -----------------------------------------------------------

TRACKED = ("go", "defeat", "deliver", "speak")


def make_step(store: WorldStore, step: QuestStep | str, where: dict[str, Any] | None = None) -> dict[str, Any]:
    """A stored step. A typed step whose place or person the world knows is tracked by the
    game; anything it can't pin down stays for the DM to judge."""
    if isinstance(step, str):
        step = QuestStep(text=step)
    rec: dict[str, Any] = {"text": step.text.strip(), "done": False, "kind": "other"}
    kind = step.do.value
    target = step.target.strip()
    if kind in ("go", "defeat"):
        place = _match(store, target, PLACE_KINDS) if target else None
        m = place_marker(store, place, "step") if place else None
        if m is None and kind == "defeat" and where:
            m, place = where, store.get_entity(where.get("place_id") or "")  # "drive off the wolves", at the quest's place
        if m and place:
            rec.update(kind=kind, target=m["place"], target_id=m["place_id"], hex=m["hex"], region=place["kind"] == "region")
    elif kind in ("deliver", "speak"):
        npc = _match(store, target, ("npc",)) if target else None
        if npc:
            rec.update(kind=kind, target=npc["name"], target_id=npc["id"])
    return rec


def _region_at(store: WorldStore, hex_: list[int]) -> str | None:
    return next(
        (h.get("region_id") for h in store.load_map()["hexes"] if [h["col"], h["row"]] == list(hex_)),
        None,
    )


def _at(store: WorldStore, s: dict[str, Any], hex_: list[int] | None, region: list[str | None]) -> bool:
    if not hex_:
        return False
    if s.get("region"):
        if not region:
            region.append(_region_at(store, hex_))
        return region[0] == s.get("target_id")
    return s.get("hex") == list(hex_)


def _named(text: str, name: str) -> bool:
    """The player named this person: their full name, or a first or last name of 3+ letters."""
    low = text.lower()
    parts = [name.lower(), *(w for w in name.lower().replace(",", " ").split() if len(w) >= 3)]
    skip = {"the", "old", "young", "lady", "lord", "sir", "dame", "brother", "sister", "mother", "father"}
    return any(re.search(rf"\b{re.escape(p)}\b", low) for p in parts if p not in skip)


def _parcel(sheet: dict[str, Any], s: dict[str, Any]) -> dict[str, Any] | None:
    """The item a delivery step is about, if the hero carries it."""
    inv = [i for i in sheet.get("inventory", []) if not i.get("equipped")]
    if s.get("item"):
        return next((i for i in inv if i["name"] == s["item"]), None)
    words = {w for w in re.findall(r"[a-z']{4,}", s["text"].lower())}
    return next((i for i in inv if words & set(re.findall(r"[a-z']{4,}", i["name"].lower()))), None)


def track(
    store: WorldStore,
    event: str,
    character: dict[str, Any],
    party: list[dict[str, Any]],
    turn: int,
    *,
    hex_: list[int] | None = None,
    text: str = "",
    here: str | None = None,
) -> list[dict[str, Any]]:
    """Tick off typed steps when the thing they ask for happens. ``event`` is "arrive"
    (the hero reached ``hex_``), "victory" (won a fight at ``hex_``) or "speak" (the
    player's words ``text`` in the settlement ``here``). Returns the quests that closed."""
    quests = all_quests(store)
    kinds = {"arrive": ("go",), "victory": ("defeat",), "speak": ("speak", "deliver")}.get(event, ())
    region: list[str | None] = []
    closed = []
    for q in quests:
        if q["status"] != "active":
            continue
        for n, s in enumerate(q["objectives"], 1):
            if s["done"] or s.get("kind") not in kinds:
                continue
            if s["kind"] in ("go", "defeat"):
                if not _at(store, s, hex_, region):
                    continue
            else:
                npc = store.get_entity(s.get("target_id") or "")
                if not npc or npc["data"].get("status") == "dead":
                    continue
                if npc["data"].get("settlement_id") and npc["data"]["settlement_id"] != here:
                    continue
                if not _named(text, npc["name"]):
                    continue
                if s["kind"] == "deliver":
                    item = _parcel(character, s)
                    if item is None and s.get("item"):
                        continue  # a job's parcel: no parcel, no delivery
                    if item is not None:
                        itm.remove_item(character, item["id"])
            s["done"] = True
            q["updated"] = time.time()
            if all(x["done"] for x in q["objectives"]):
                _complete(store, q, character, party, turn)
                closed.append(q)
                break
            store.add_message("quest", f"{q['title']}: {s['text']} (done).", {"event": "step", "quest": q, "step": n}, turn)
    _save(store, quests)
    return closed


# ---- the DM's brief ------------------------------------------------------------------


# ---- markers on the map ---------------------------------------------------------------

PLACE_KINDS = ("settlement", "poi", "region")


def _region_hex(store: WorldStore, region_id: str) -> list[int] | None:
    """The region's hex nearest its middle (a region has no single spot of its own)."""
    cells = [(h["col"], h["row"]) for h in store.load_map()["hexes"] if h.get("region_id") == region_id]
    if not cells:
        return None
    mc = sum(c for c, _ in cells) / len(cells)
    mr = sum(r for _, r in cells) / len(cells)
    c, r = min(cells, key=lambda x: (x[0] - mc) ** 2 + (x[1] - mr) ** 2)
    return [c, r]


def place_marker(store: WorldStore, place: dict[str, Any] | None, source: str) -> dict[str, Any] | None:
    if not place:
        return None
    d = place["data"]
    if place["kind"] == "npc":
        return place_marker(store, store.get_entity(d.get("settlement_id") or ""), source)
    if place["kind"] == "faction":
        return place_marker(store, store.get_entity(d.get("home_region_id") or ""), source)
    hex_ = d.get("hex") if place["kind"] in ("settlement", "poi") else _region_hex(store, place["id"])
    if not hex_:
        return None
    return {"place_id": place["id"], "place": place["name"], "hex": list(hex_), "source": source}


def locate(store: WorldStore, name: str) -> dict[str, Any] | None:
    """Where the DM said the work is, if it names a town, place or region of the world."""
    if not name.strip():
        return None
    return place_marker(store, _match(store, name, PLACE_KINDS), "dm")


def giver_marker(store: WorldStore, giver: dict[str, Any] | None) -> dict[str, Any] | None:
    """Failing that, where the person who asked can be found."""
    return place_marker(store, giver, "giver")


def markers(store: WorldStore) -> list[dict[str, Any]]:
    """Quest markers for the map: quests on offer or under way that point somewhere."""
    out = []
    for q in all_quests(store):
        if q["status"] not in ("offered", "active"):
            continue
        m = q.get("marker")
        if m:
            out.append({"quest_id": q["id"], "title": q["title"], "status": q["status"], **m})
    return out


def set_marker(store: WorldStore, quest_id: str, place_id: str | None) -> dict[str, Any]:
    """The player pins a quest to a place, or clears its marker (place_id None)."""
    quests = all_quests(store)
    q = _find(quests, quest_id)
    if q["status"] not in ("offered", "active"):
        raise ValueError("Only quests on offer or under way have markers")
    if place_id:
        place = store.get_entity(place_id)
        if not place or place["kind"] not in PLACE_KINDS:
            raise ValueError("Pick a town, place or region")
        m = place_marker(store, place, "player")
        if not m:
            raise ValueError(f"{place['name']} isn't on the map")
        q["marker"] = m
    else:
        q["marker"] = None
    q["updated"] = time.time()
    _save(store, quests)
    return q


def brief(store: WorldStore) -> str:
    live = active(store)
    if not live:
        return ""
    lines = []
    for q in live:
        steps = "; ".join(
            f"{i}. {s['text']}{' (done)' if s['done'] else ' (game tracks)' if s.get('kind') in TRACKED else ''}"
            for i, s in enumerate(q["objectives"], 1)
        )
        where = f" at {q['marker']['place']}" if q.get("marker") else ""
        lines.append(f"- {q['title']} (for {q['giver']}{where}): {steps}")
    return "ACTIVE QUESTS:\n" + "\n".join(lines)
