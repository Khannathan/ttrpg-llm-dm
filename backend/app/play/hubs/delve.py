"""Story delves in play (rework stage 12): start one at a grind spot, take its steps, get paid.

The rules live in ``play.delves``; this is the glue to checks, fights, the DM and quests.
"""

from __future__ import annotations

import time
from typing import Any

from app.llm.client import LLMError
from app.llm.structured import LLMService
from app.play import challenge as chl
from app.play import delves as dlv
from app.play import track as trk
from app.play import grind as grd
from app.play import quests as qst
from app.play.cards import rewards as crw
from app.play.dm import check_label, dm_scene
from app.play.hubs import core as _core
from app.play.hubs import fights as _fights
from app.rules.dice import Dice
from app.storage.world_store import WorldStore

ACTIONS = ("start", "next", "choose", "leave")


async def _scene(llm: LLMService, store: WorldStore, play: dict[str, Any], character: dict[str, Any], d: dict[str, Any], step: dict[str, Any]) -> None:
    """The DM's words for a step, or the game's own when the DM is busy."""
    words = dlv.scene_words(d, step)
    task = (
        f"The party is on a delve into {d['name']} ({d['region']}). Step {d['at'] + 1} of {len(d['steps'])}: {words} "
        "Describe this moment in one short paragraph, second person, ending before anything is resolved."
    )
    try:
        scene = await dm_scene(llm, store, character, _core._party_hex(store), task)
        words = scene.narration
    except LLMError:
        pass
    store.add_message("dm", words, {"delve": d["spot"], "step": d["at"]}, play["turn"])


def _specs(spot: dict[str, Any], step: dict[str, Any], rng: Any) -> list[dict[str, Any]]:
    if step.get("boss"):
        if spot.get("boss"):
            return [{**spot["boss"], "count": 1}]
        top = max(spot["foes"], key=lambda f: {"minion": 0, "standard": 1, "elite": 2, "boss": 3}.get(f.get("threat"), 1))
        return [{**top, "threat": "elite", "count": 1}]
    return grd.fight_specs(spot, 1, rng)


def finish(store: WorldStore, play: dict[str, Any], character: dict[str, Any]) -> None:
    """Pay out a delve that has ended and tick off any notice asking for it."""
    d = play.get("delve")
    if not d or not d.get("over"):
        return
    pay = dlv.payout(d)
    for hero in [character, *_core._fellows(store, character)]:
        hero["xp"] = int(hero.get("xp", 0)) + pay["xp"]
        hero["gold"] = int(hero.get("gold", 0)) + pay["gold"]
        if pay["card"]:
            crw.offer(hero, "quest")
        if hero is not character:
            _core._save_character(store, hero)
    extra = ""
    if pay["card"]:
        extra = " A card offer waits on your deck screen."
    how = {"cleared": "You clear", "lost": "You are driven out of", "left": "You leave"}.get(d["result"], "You leave")
    play["turn"] += 1
    store.add_message(
        "quest",
        f"{how} {d['name']}: {d['cleared']} of {len(d['steps'])} steps. +{pay['xp']} XP, +{pay['gold']} gold.{extra}",
        {"delve": dlv.view(d), "pay": pay},
        play["turn"],
    )
    store.log_event("delve", {"spot": d["spot"], "result": d["result"], "cleared": d["cleared"]})
    if d["result"] == "cleared":
        from app.play.hubs import companions as _cmp

        trk.add(store, character, "delves", 1, play["turn"])
        _cmp.deed(store, play, "delve", f"{d['name']} is cleared")
        _cmp.chatter(store, play, "delve", place=d["name"], hero=character["name"].split()[0])
        quests = qst.all_quests(store)
        for q in quests:
            if q["status"] != "active":
                continue
            hit = [s for s in q["objectives"] if s.get("kind") == "delve" and s.get("target_id") == d["spot"] and not s["done"]]
            for s in hit:
                s["done"] = True
                q["updated"] = time.time()
            if hit and all(s["done"] for s in q["objectives"]):
                qst._complete(store, q, character, _core._party(store, play), play["turn"])
        qst._save(store, quests)
    play["delve"] = None


def after_check(store: WorldStore, play: dict[str, Any], character: dict[str, Any], success: bool) -> None:
    d = play.get("delve")
    if d and (dlv.current(d) or {}).get("kind") == "check":
        dlv.checked(d, success)
        finish(store, play, character)


def after_fight(store: WorldStore, play: dict[str, Any], character: dict[str, Any], status: str) -> None:
    d = play.get("delve")
    if d and (dlv.current(d) or {}).get("kind") == "fight":
        dlv.fought(d, status == "victory")
        finish(store, play, character)


async def delve_action(llm: LLMService, dice: Dice, store: WorldStore, action: str, option: int | None = None) -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError(_core.fight_busy(play))
    if play.get("challenge"):
        raise _core.PlayError("Finish the challenge first")
    d = play.get("delve")
    if (play.get("vesper") or {}).get("run"):
        raise _core.PlayError("Leave the abbey before starting a delve")
    if action == "start":
        if d:
            raise _core.PlayError(f"You're already delving into {d['name']}")
        spot = grd.spot_at(store, _core._party_hex(store))
        if not spot or not (spot["foes"] or spot.get("boss")):
            raise _core.PlayError("There's no delve here: they wait at grind spots on the map")
        d = play["delve"] = dlv.plan(spot, dice.rng.randrange(1 << 30))
        play["turn"] += 1
        store.add_message("quest", f"You set out into {d['name']}: {len(d['steps'])} steps to the heart of it.", {"delve": d["spot"]}, play["turn"])
        await _scene(llm, store, play, character, d, d["steps"][0])
        store.set_meta("play", play)
        return _core.view(store)
    if not d:
        raise _core.PlayError("You're not on a delve")
    step = dlv.current(d)
    if action == "leave":
        d.update(over=True, result="left")
        finish(store, play, character)
        _core._save_character(store, character)
        store.set_meta("play", play)
        return _core.view(store)
    if action == "choose":
        try:
            picked = dlv.chose(d, int(option if option is not None else -1))
        except ValueError as e:
            raise _core.PlayError(str(e)) from e
        play["turn"] += 1
        store.add_message("player", picked + ".", {"delve": d["spot"]}, play["turn"])
        from app.play.hubs import companions as _cmp

        bold = int(option or 0) == 0
        _cmp.deed(store, play, "bold" if bold else "careful", "you take the bold way" if bold else "you take the careful way")
        nxt = dlv.current(d)
        if nxt:
            await _scene(llm, store, play, character, d, nxt)
        finish(store, play, character)
        _core._save_character(store, character)
        store.set_meta("play", play)
        return _core.view(store)
    if action != "next" or not step:
        raise _core.PlayError("Unknown delve step")
    if step["kind"] == "choice":
        raise _core.PlayError("Choose a way forward first")
    if step["kind"] == "check":
        label = check_label(step["skill"].lower().replace(" ", "_"))
        play["pending_check"] = {
            "skill": step["skill"].lower().replace(" ", "_"), "label": label, "dc": step["dc"],
            "reason": step["reason"], "mode": "normal",
            "modifier": _core_check_mod(character, step["skill"]), "hero": character["id"], "name": character["name"],
            "stake": chl.stake(label, character), "target": chl.target(step["dc"]),
        }  # fmt: skip
        store.set_meta("play", play)
        from app.play.hubs import story as _story

        return await _story.roll_check(llm, dice, store)
    spot = grd.get(store, d["spot"])
    if not spot:
        d.update(over=True, result="left")
        finish(store, play, character)
        store.set_meta("play", play)
        return _core.view(store)
    specs = _specs(spot, step, dice.rng)
    fight = _fights._new_card_fight(store, play, character, specs, dice, foe_level=dlv.fight_level(d, step))
    fight.battle["delve"] = {"spot": d["spot"], "step": d["at"]}
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message("combat", dlv.scene_words(d, step), {"delve": d["spot"], "step": d["at"]}, play["turn"])
    _fights._open_fight(store, play, character, fight)
    if fight.status != "active":
        await _fights._end_combat(llm, store, play, character, fight, dice)
    return await _fights._finish(llm, store, play, character)


def _core_check_mod(sheet: dict[str, Any], skill: str) -> int:
    from app.play.dm import check_modifier

    return check_modifier(sheet, skill.lower().replace(" ", "_"))
