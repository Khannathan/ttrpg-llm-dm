"""Companions on cards (rework stage 14): deeds move approval, bond cards, everyday lines,
the bench at camp, and a companion's goal as a chain of delves."""

from __future__ import annotations

import random
from typing import Any

from app.play import approval as apv
from app.play import banter
from app.play import quests as qst
from app.play.hubs import core as _core
from app.storage.world_store import WorldStore


def _day(store: WorldStore) -> int:
    from app.play import clock as clk

    return int(clk.read(store)["day"])


def deed(
    store: WorldStore,
    play: dict[str, Any],
    kind: str,
    why: str,
    party: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """The game recorded a deed: companions who care approve or not, and say so in the log.
    With ``party`` given (sheets the caller is about to save) the sheets are changed in place
    and not saved here."""
    mine = party is None
    party = _core._party(store, play) if mine else [c for c in party if c.get("companion", {}).get("status") == "active"]
    if not party:
        return []
    changes = apv.record(party, kind, _day(store))
    text = apv.line(changes, why)
    if text:
        store.add_message("companion_mood", text, {"deed": kind, "changes": changes}, play["turn"])
        store.log_event("approval", {"deed": kind, "changes": [{k: c[k] for k in ("id", "delta")} for c in changes]})
    gone = {c["id"] for c in changes if c["leave"]}
    by_id = {c["id"]: c for c in party}
    for ch in changes:
        if ch["leave"]:
            store.add_message("companion_left", f"{ch['name']} has had enough and leaves the party.", {"id": ch["id"]}, play["turn"])
        elif ch["warn"]:
            store.add_message(
                "companion_warn",
                f"{ch['name']} is unhappy with how things are going. Keep crossing them and they'll leave.",
                {"id": ch["id"]},
                play["turn"],
            )
        for oid, fell in ch["bond"].items():
            if oid in gone or ch["id"] in gone:
                continue
            c, o = by_id[ch["id"]], by_id[oid]
            if fell["split"]:
                leaver = min((c, o), key=lambda x: x["companion"]["approval"])
                gone.add(leaver["id"])
                store.add_message(
                    "companion_left",
                    f"{leaver['name']} won't travel another day beside {(o if leaver is c else c)['name']}, and leaves the party.",
                    {"id": leaver["id"]},
                    play["turn"],
                )
            elif fell["clash"]:
                store.add_message(
                    "companion_warn",
                    f"{c['name']} and {o['name']} are at each other's throats. {c['name']} wants you to choose: "
                    f"part ways with {o['name']}, or expect one of them to walk.",
                    {"id": c["id"], "other": oid},
                    play["turn"],
                )
    for c in party:
        if c["id"] in gone:
            c["companion"]["status"] = "left"
            qst.drop_personal(store, c["id"], play["turn"])
        if mine or c["id"] in gone:
            _core._save_character(store, c)
    if gone:
        play["companions"] = [x for x in play.get("companions", []) if x not in gone]
    return changes


def chatter(store: WorldStore, play: dict[str, Any], event: str, rng: random.Random | None = None, **words: str) -> None:
    """Now and then a companion says an everyday line from the code's bank (no DM call)."""
    party = _core._party(store, play)
    if not party:
        return
    rng = rng or random.Random(f"{play.get('turn')}:{event}")
    if rng.random() > banter.ODDS.get(event, 0.5):
        return
    c = party[int(play.get("turn", 0)) % len(party)]
    text = banter.line(c, event, rng, **words)
    if text:
        store.add_message("companion", text, {"name": c["name"], "id": c["id"], "banter": event}, play["turn"])


def bench(store: WorldStore, companion_id: str, on: bool) -> dict[str, Any]:
    """Leave a companion at camp, or call them back. Only at camp (after making camp today)
    or in a settlement."""
    from app.play import parties as pty
    from app.play import shop
    from app.storage.world_store import ADVENTURE

    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    at_camp = play.get("long_rest_day") == _day(store)
    if not at_camp and not shop.settlement_here(store):
        raise _core.PlayError("Bench or call back companions at camp (after making camp today) or in a settlement")
    if companion_id not in play.get("companions", []):
        raise _core.PlayError("They aren't travelling with you")
    c = store.get_character(companion_id)
    if not c:
        raise _core.PlayError("No such companion")
    status = c["companion"].get("status")
    if on:
        if status != "active":
            raise _core.PlayError(f"{c['name']} isn't with the party")
        c["companion"]["status"] = "benched"
        text = f"{c['name']} stays behind at camp. Call them back at any camp or settlement."
    else:
        if status != "benched":
            raise _core.PlayError(f"{c['name']} isn't waiting at camp")
        if pty.companion_room(store, ADVENTURE.get()) < 1:
            raise _core.PlayError(f"Your party is full: {pty.MAX_SIZE} at most, companions included")
        c["companion"]["status"] = "active"
        text = f"{c['name']} rejoins the party."
    _core._save_character(store, c)
    play["turn"] += 1
    store.add_message("party", text, {"id": companion_id, "benched": on}, play["turn"])
    store.set_meta("play", play)
    return _core.view(store)


def goal_chain(store: WorldStore, companion_id: str, level: int) -> None:
    """Turn a companion quest's steps into delves at grind spots near the party, one spot a
    step, about the hero's level (``play.delves``). Each delve cleared there ticks its step."""
    from app.play import grind as grd
    from app.worldgen.hexmap import hex_distance

    quests = qst.all_quests(store)
    quest = next((q for q in quests if q.get("companion_id") == companion_id), None)
    if not quest or any(o.get("kind") == "delve" for o in quest["objectives"]):
        return
    here = (store.get_meta("party") or {}).get("hex") or [0, 0]
    spots = [s for s in grd.compute(store) if s["foes"] or s.get("boss")]
    if not spots:
        return

    def fit(s: dict[str, Any]) -> tuple[int, int]:
        off = max(0, s["band"][0] - level) * 3 + max(0, level - s["band"][1])
        return off, hex_distance(tuple(here), tuple(s["hex"]))

    ranked = sorted(spots, key=fit)
    used: list[str] = []
    for o in quest["objectives"]:
        spot = next((s for s in ranked if s["id"] not in used), ranked[0])
        used.append(spot["id"])
        o.update(kind="delve", target=spot["name"], target_id=spot["id"], hex=spot["hex"])
        o["text"] = f"{o['text'].rstrip('.')}: clear a delve at {spot['name']}"[:160]
    qst._save(store, quests)
