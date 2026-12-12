"""The notice board: small jobs every settlement posts, made by code with no model call.

Three kinds, all built from what the world already holds:

* **Bounties** on the foes of the town's region, to be fought at a nearby place (or anywhere
  in the region), then reported back to whoever posted it.
* **Deliveries**: a sealed parcel to carry to someone in another settlement.
* **Errands** for the faction that runs the town: scout a place in a rival faction's home
  region, then report back.

The board changes every game day and is the same for every hero in the world. Taking a job
puts it straight in the quest log as an active quest whose steps the game tracks (see
``quests.track``). Jobs sit beside the DM's own quests, not in place of them.
"""

from __future__ import annotations

import random
import time
import uuid
from typing import Any

from app.play import narrate as nar
from app.play import quests as qst
from app.rules import items as itm
from app.storage.world_store import WorldStore
from app.worldgen.hexmap import hex_distance

POSTINGS = {"hamlet": 1, "outpost": 1, "village": 2, "town": 3, "fortress": 2, "city": 3, "capital": 3}
FAR = 8  # hexes: a delivery further than this is a medium job


def _alive(e: dict[str, Any]) -> bool:
    return e["data"].get("status") not in ("dead", "ruined")


def _people(store: WorldStore, settlement_id: str) -> list[dict[str, Any]]:
    return [n for n in store.list_entities("npc") if n["data"].get("settlement_id") == settlement_id and _alive(n)]


def _spot(store: WorldStore, rng: random.Random, region_id: str | None) -> dict[str, Any] | None:
    """A place in the region to send the hero: one of its sites, else the region itself."""
    sites = [p for p in store.list_entities("poi") if p["data"].get("region_id") == region_id and p["data"].get("hex")]
    if sites:
        return rng.choice(sites)
    return store.get_entity(region_id) if region_id else None


def _step(store: WorldStore, kind: str, text: str, target: dict[str, Any], **extra: Any) -> dict[str, Any]:
    step: dict[str, Any] = {"text": text, "done": False, "kind": kind, "target": target["name"], "target_id": target["id"]}
    if kind in ("go", "defeat"):
        m = qst.place_marker(store, target, "job")
        if not m:
            return {"text": text, "done": False, "kind": "other"}
        step.update(hex=m["hex"], region=target["kind"] == "region")
    return {**step, **extra}


def _bounty(store: WorldStore, rng: random.Random, town: dict[str, Any], giver: dict[str, Any] | None) -> dict[str, Any] | None:
    region = store.get_entity(town["data"].get("region_id") or "")
    foes = [f for f in (region or {}).get("data", {}).get("foes") or [] if f.get("name")]
    spot = _spot(store, rng, (region or {}).get("id"))
    if not foes or not spot:
        return None
    foe = rng.choice(foes)
    many = nar.plural(foe["name"]).lower()
    who = giver["name"] if giver else f"The {town['name']} watch"
    steps = [_step(store, "defeat", f"Fight the {many} at {spot['name']}", spot)]
    if giver:
        steps.append(_step(store, "speak", f"Tell {giver['name']} it's done", giver))
    return {
        "kind": "bounty",
        "giver": who,
        "title": f"Bounty: {many} near {spot['name']}"[:80],
        "summary": f"{who} posts a bounty on the {many} troubling {spot['name']}.",
        "steps": steps,
        "size": "small",
    }


def _delivery(store: WorldStore, rng: random.Random, town: dict[str, Any], giver: dict[str, Any] | None) -> dict[str, Any] | None:
    here = town["data"].get("hex")
    if not giver or not here:
        return None
    others = [
        t for t in store.list_entities("settlement")
        if t["id"] != town["id"] and t["data"].get("hex") and _alive(t) and _people(store, t["id"])
    ]  # fmt: skip
    if not others:
        return None
    others.sort(key=lambda t: hex_distance(tuple(here), tuple(t["data"]["hex"])))
    dest = rng.choice(others[:3])
    to = rng.choice(_people(store, dest["id"]))
    parcel = f"Sealed parcel for {to['name']}"[:60]
    far = hex_distance(tuple(here), tuple(dest["data"]["hex"])) > FAR
    return {
        "kind": "delivery",
        "title": f"Delivery to {dest['name']}"[:80],
        "summary": f"{giver['name']} needs a parcel carried to {to['name']} in {dest['name']}.",
        "steps": [_step(store, "deliver", f"Give the parcel to {to['name']} in {dest['name']}", to, item=parcel)],
        "size": "medium" if far else "small",
        "parcel": parcel,
    }


def _errand(store: WorldStore, rng: random.Random, town: dict[str, Any], giver: dict[str, Any] | None) -> dict[str, Any] | None:
    faction = store.get_entity(town["data"].get("ruling_faction_id") or "")
    if not faction or not giver:
        return None
    rivals = [store.get_entity(r) for r in faction["data"].get("rival_ids") or []]
    rivals = [r for r in rivals if r and r["data"].get("home_region_id")]
    if not rivals:
        return None
    rival = rng.choice(rivals)
    spot = _spot(store, rng, rival["data"]["home_region_id"])
    if not spot:
        return None
    return {
        "kind": "errand",
        "title": f"Watch the {rival['name']}"[:80],
        "summary": f"{giver['name']} wants eyes on what the {rival['name']} are doing at {spot['name']}, "
        f"for the {faction['name']}.",
        "steps": [
            _step(store, "go", f"Scout {spot['name']}", spot),
            _step(store, "speak", f"Report to {giver['name']}", giver),
        ],
        "size": "small",
    }


def _delve(store: WorldStore, rng: random.Random, town: dict[str, Any], giver: dict[str, Any] | None) -> dict[str, Any] | None:
    """A story delve at one of the region's grind spots (``play.delves``)."""
    from app.play import grind as grd

    region_id = town["data"].get("region_id")
    spots = [s for s in grd.compute(store) if s["region_id"] == region_id and (s["foes"] or s.get("boss"))]
    if not spots:
        return None
    spot = rng.choice(spots)
    who = giver["name"] if giver else f"The {town['name']} council"
    step = {"text": f"Clear a delve at {spot['name']}", "done": False, "kind": "delve", "target": spot["name"],
            "target_id": spot["id"], "hex": spot["hex"]}  # fmt: skip
    return {
        "kind": "delve",
        "giver": who,
        "title": f"Delve: the heart of {spot['name']}"[:80],
        "summary": f"{who} wants someone to go all the way into {spot['name']} (levels {spot['band'][0]}-{spot['band'][1]}).",
        "steps": [step],
        "size": "medium",
    }


MAKERS = {"bounty": _bounty, "delivery": _delivery, "errand": _errand, "delve": _delve}


def postings(store: WorldStore, town: dict[str, Any], day: int) -> list[dict[str, Any]]:
    """Today's notices in this settlement (the same for every hero)."""
    rng = random.Random(f"{store.get_world_meta('seed')}:{town['id']}:{day}:board")
    people = _people(store, town["id"])
    out: list[dict[str, Any]] = []
    order = ["bounty", "delivery", "errand", "delve"]
    rng.shuffle(order)
    for n in range(POSTINGS.get(town["data"].get("kind", "village"), 1)):
        for kind in order[n:] + order[:n]:  # each slot tries a different kind first
            giver = rng.choice(people) if people else None
            job = MAKERS[kind](store, rng, town, giver)
            if job and all(j["title"] != job["title"] for j in out):
                job.setdefault("giver", giver["name"] if giver else town["name"])
                job.update(id=f"job:{town['id']}:{day}:{n}", giver_id=giver["id"] if giver else None)
                out.append(job)
                break
    return out


def board(store: WorldStore, town: dict[str, Any], day: int, level: int) -> list[dict[str, Any]]:
    """What the hero sees: today's notices with their pay, and which they've taken."""
    taken = {q.get("job_id") for q in qst.all_quests(store)}
    return [{**j, "reward": qst.reward(j["size"], level), "taken": j["id"] in taken} for j in postings(store, town, day)]


def take(store: WorldStore, town: dict[str, Any], day: int, job_id: str, character: dict[str, Any], turn: int) -> dict[str, Any]:
    """Take a notice: it becomes an active quest, and a delivery's parcel goes in the pack."""
    job = next((j for j in postings(store, town, day) if j["id"] == job_id), None)
    if job is None:
        raise ValueError("That notice is gone")
    quests = qst.all_quests(store)
    if any(q.get("job_id") == job_id for q in quests):
        raise ValueError("You already took that job")
    if sum(q["status"] == "active" and not q.get("companion_id") for q in quests) >= qst.MAX_ACTIVE:
        raise ValueError(f"You already have {qst.MAX_ACTIVE} quests under way. Finish or abandon one first.")
    first = next((s for s in job["steps"] if s.get("hex")), None)
    marker = (
        {"place_id": first["target_id"], "place": first["target"], "hex": first["hex"], "source": "job"}
        if first
        else qst.giver_marker(store, store.get_entity(job["steps"][0].get("target_id") or ""))
    )
    quest = {
        "id": f"quest:{uuid.uuid4().hex[:8]}",
        "job_id": job_id,
        "title": job["title"],
        "giver": job["giver"],
        "giver_id": job["giver_id"],
        "summary": job["summary"],
        "objectives": [dict(s) for s in job["steps"]],
        "size": job["size"],
        "reward": qst.reward(job["size"], int(character.get("level", 1))),
        "status": "active",
        "marker": marker,
        "day_offered": day,
        "day_closed": None,
        "updated": time.time(),
    }
    quests.append(quest)
    store.save_quests(quests)
    if job.get("parcel"):
        itm.add_item(character, itm.make_item("trinket", job["parcel"], description=job["summary"], source=job["giver"]))
    store.add_message("quest", f"You take a job from the notice board: {job['title']}.", {"event": "accepted", "quest": quest}, turn)
    return quest
