"""The hero: powers, levels, rests, the deck, relics, artifacts, gear, subclasses.

Part of the play session (see ``app.play.session``, which re-exports every name)."""

from __future__ import annotations

import random
import time
from typing import Any
from app.llm.client import LLMError
from app.llm.structured import LLMService
from app.play import chronicle as chron
from app.play import clock as clk
from app.play import loot as loot_
from app.play import quests as qst
from app.play import artifacts as arts
from app.worldgen.settings import addon_on
from app.play import shop
from app.play import world as wld
from app.play import parties as pty
from app.play import narrate as nar
from app.play import relics as rel
from app.play import rations as food
from app.play import mounts as mnt
from app.art import gallery
from app.play.cards import catalog as cat
from app.play.cards import building as cbuild
from app.play.cards import decks as cdecks
from app.play.cards import gimmicks as cgm
from app.play.cards import rewards as crw
from app.play.cards import statuses as cst
from app.play.dm import dm_camp
from app.characters import powers as pw
from app.characters import subclass as sub_
from app.rules import abilities as abl
from app.rules import growth
from app.rules import items as itm
from app.rules import leveling as lvl
from app.rules.character import hp_scale
from app.rules.dice import Dice
from app.storage.world_store import WorldStore
from app.worldgen import statuses as wst
from app.play.hubs import core as _core
from app.play.hubs import fights as _fights
from app.play.hubs import story as _story
from app.play.hubs import town as _town


# ---- spells and abilities outside a fight -------------------------------------------


async def use_power(
    llm: LLMService,
    dice: Dice,
    store: WorldStore,
    power_id: str,
    target_id: str | None = None,
    text: str = "",
) -> dict[str, Any]:
    """Use an ability while exploring. Heals and wards are settled by code on the spot;
    anything else is described to the DM, who narrates what it does."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("In a fight, use abilities from the fight panel")
    await _story._ensure_powers(llm, store, play, character)
    power = next((p for p in character.get("powers", []) if p["id"] == power_id), None)
    if not power:
        raise _core.PlayError("You don't know that ability")
    if power["effect"] == "shield":
        raise _core.PlayError("Wards fade between fights; save it for a fight")
    res = character.setdefault("resources", {})
    try:
        spent = abl.spend(power, res, in_fight=False)
    except ValueError as exc:
        raise _core.PlayError(str(exc)) from exc
    paid = f" ({spent})" if spent else ""
    if power["effect"] == "heal":
        n = abl.numbers(power, character)
        party = [character, *_core._party(store, play)]
        targets = party if power.get("area") else [
            next((c for c in party if c["id"] == target_id), character)
        ]
        parts = []
        for t in targets:
            roll = dice.roll(n["dice"])
            healed = min(roll.total * hp_scale(t), t["max_hp"] - t["hp"])
            t["hp"] += healed
            parts.append(f"{t['name']} recovers {healed} HP ({roll.detail}{_core._times(t)})")
            if t is not character:
                _core._save_character(store, t)
        play["turn"] += 1
        store.add_message(
            "power",
            f"{character['name']} uses {power['name']}{paid}: " + "; ".join(parts) + ".",
            {"power": power["name"], "effect": power["effect"]},
            play["turn"],
        )
        _core._save_character(store, character)
        store.set_meta("play", play)
        return _core.view(store)
    _core._save_character(store, character)
    said = text.strip() or f"I use {power['name']}."
    note = (
        f"(The player uses their ability {power['name']}{paid}: {power['description']} "
        + (
            f"Its numbers if it comes to that: {abl.summary(power, character, pw.ruleset_of(store, character))} "
            if power["effect"] != "utility"
            else ""
        )
        + "Narrate what it does here; its cost is already paid.)\n"
    )
    return await _story.act(llm, dice, store, said, power_note=note)


# ---- leveling ------------------------------------------------------------------


def _class_of(store: WorldStore, character: dict[str, Any]) -> dict[str, Any]:
    return store.get_entity(character["class"]["id"]) or {
        "name": character["class"]["name"],
        "data": {},
    }


def _companion_levels(
    store: WorldStore, play: dict[str, Any], ally: dict[str, Any]
) -> None:
    """Companions level up on their own as soon as they have the XP, and at level 3 take a path."""
    for gained in lvl.auto_level(ally, _hero_class(store, ally)):
        feats = "".join(
            f" They learn {f['name']}." for f in gained["features"] + gained["powers"]
        )
        store.add_message(
            "level",
            f"{ally['name']} reaches level {gained['level']} (+{gained['hp_gain']} HP).{feats}",
            {"id": ally["id"], **gained},
            play["turn"],
        )
    chosen = sub_.companion_pick(store, ally, [store.get_character(play["character_id"]) or {}, *_core._party(store, play)])
    if chosen:
        _announce_path(store, play, ally, chosen)


def _announce_path(store: WorldStore, play: dict[str, Any], ally: dict[str, Any], chosen: dict[str, Any]) -> None:
    """A companion has taken up a subclass: give them its abilities so far and tell the story."""
    learned = abl.refresh_powers(ally, pw.progression_of(store, ally), pw.ruleset_of(store, ally))
    gains = "".join(f" They learn {x['name']}." for x in chosen["data"].get("features", []) + learned)
    store.add_message(
        "level",
        f"{ally['name']} takes up the path of the {chosen['name']}.{gains}",
        {"id": ally["id"], "subclass": ally["subclass"], "powers": [p["name"] for p in learned]},
        play["turn"],
    )
    store.log_event("subclass_chosen", {"id": ally["id"], "subclass": chosen["id"]})


async def _companion_paths(llm: LLMService, store: WorldStore, play: dict[str, Any]) -> None:
    """At a long rest, the DM writes a path for any companion who reached level 3 with none to take."""
    hero = store.get_character(play["character_id"]) or {}
    for ally in _core._party(store, play):
        if not sub_.due(ally):
            continue
        if not ally.get("subclass_pending"):  # companions from before subclasses, or a path appeared since
            chosen = sub_.companion_pick(store, ally, [hero, *_core._party(store, play)])
            if chosen:
                _announce_path(store, play, ally, chosen)
                _core._save_character(store, ally)
                continue
        made = await sub_.companion_path(llm, store, ally)
        if made:
            _announce_path(store, play, ally, made)
        _core._save_character(store, ally)


def _hero_class(store: WorldStore, character: dict[str, Any]) -> dict[str, Any]:
    """The hero's class with their subclass's abilities folded into its list, for leveling."""
    klass = _class_of(store, character)
    if not character.get("subclass"):
        return klass
    return {**klass, "data": {**klass.get("data", {}), "abilities": pw.progression_of(store, character)}}


def level_preview(store: WorldStore) -> dict[str, Any]:
    _, character = _core._require(store)
    st = lvl.status(character)
    return {
        "status": st,
        "next": lvl.preview(character, _hero_class(store, character))
        if st["pending"]
        else None,
    }


def level_up(
    store: WorldStore, choice: lvl.LevelUpChoice, dice: Dice | None = None
) -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Finish the fight before you level up")
    try:
        gained = lvl.level_up(character, _hero_class(store, character), choice, dice)
    except lvl.LevelUpError as exc:
        raise _core.PlayError(str(exc)) from exc
    play["turn"] += 1
    parts = [f"+{gained['hp_gain']} HP" + (f" (rolled {gained['rolled']})" if gained["rolled"] else "")]
    parts += [f"{a} +{n}" for a, n in gained["increases"].items()]
    feats = "".join(
        f" You gain {f['name']}." for f in gained["features"] + gained["powers"]
    )
    if gained.get("knack"):
        feats += f" Knack: {gained['knack']['name']} ({gained['knack']['text']})"
    elif gained["step"]["kind"] != "knack":
        feats += " " + gained["step"]["text"]
    store.add_message(
        "level",
        f"{character['name']} reaches level {gained['level']}: {', '.join(parts)}.{feats}",
        gained,
        play["turn"],
    )
    from app.play.hubs import companions as _cmp

    _cmp.chatter(store, play, "level", hero=character["name"].split()[0])
    _core._save_character(store, character)
    store.set_meta("play", play)
    store.log_event("level_up", {"id": character["id"], "level": gained["level"]})
    chron.level_reached(store, character, int(gained["level"]))
    return _core.view(store)


def _rest_powers(store: WorldStore, sheet: dict[str, Any]) -> None:
    if sheet.get("powers") is not None:
        abl.refresh_powers(
            sheet, pw.progression_of(store, sheet), pw.ruleset_of(store, sheet), rest=True
        )


SHORT_RESTS_PER_DAY = 2


def short_rests_left(store: WorldStore) -> int:
    """Short rests left today for this hero's party (the count is the adventure's own)."""
    play = _core.get_play(store) or {}
    if play.get("short_rest_day") != clk.read(store)["day"]:
        return SHORT_RESTS_PER_DAY
    return max(0, SHORT_RESTS_PER_DAY - int(play.get("short_rests", 0)))


def deck_info(store: WorldStore) -> dict[str, Any]:
    """The playing hero's cards and what they may do with them here: choose, upgrade at camp,
    or visit a trainer."""
    from app.skills import jobs

    play, character = _core._require(store)
    day = clk.read(store)["day"]
    town = shop.settlement_here(store)
    camp = play.get("long_rest_day") == day
    level = int(character.get("level", 1))
    deck = cdecks.deck_view(character, wst.of(store))
    gallery.dress_cards(store, deck["cards"])
    return {
        **deck,
        "where": cbuild.places(town, bool(town and jobs.has_guild(town)), camp, play["mode"] == "combat"),
        "camp_upgrade_left": camp and not cbuild.camp_upgrade_used(character, day),
        "free_upgrades": growth.upgrades_owed(character),
        "knacks": [k for k in growth.knack_list(character) if k["picks"]],
        "prices": {"upgrade": cbuild.upgrade_price(level), "remove": cbuild.remove_price(level)},
        "gold": int(character.get("gold", 0)),
        "rewards": crw.view(character),
    }


def card_library(store: WorldStore) -> dict[str, Any]:
    _, character = _core._require(store)
    return crw.library(character)


async def forge_card(store: WorldStore, llm: LLMService, prompt: str) -> dict[str, Any]:
    """Every 5 levels the hero may make a card of their own: a draft from the player's words.
    Ask again as often as you like; ``keep_forged`` keeps the last one."""
    from app.play.cards import forge

    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    if not crw.forges_owed(character):
        raise _core.PlayError(f"You make a card of your own every {crw.FORGE_EVERY} levels")
    if len(prompt.strip()) < 3:
        raise _core.PlayError("Say what kind of card you want")
    card = await forge.design(llm, character, prompt)
    decks_rec = cdecks.record(character)
    decks_rec["forge_draft"] = card
    _core._save_character(store, character)
    return {**card, "text": cat.card_text(card)}


def keep_forged(store: WorldStore) -> dict[str, Any]:
    play, character = _core._require(store)
    rec = cdecks.record(character)
    card = rec.pop("forge_draft", None)
    if not card or not crw.forges_owed(character):
        raise _core.PlayError("Make a card first")
    got = crw.add_card(character, card, "your own design")
    rec["forged"] = int(rec.get("forged", 0)) + 1
    _core._save_character(store, character)
    store.add_message("power", f"You make {got['name']} your own." + (" Your deck is full, so it waits among your left-out cards." if got.get("waiting") else ""),
                      {"deck": "forge"}, play["turn"])  # fmt: skip
    return deck_info(store)


def deck_change(
    store: WorldStore, action: str, card_id: str | None = None, left_out: list[str] | None = None
) -> dict[str, Any]:
    """Change the playing hero's deck: ``choose`` (which cards stay out), ``camp`` (today's
    free upgrade), ``upgrade`` or ``remove`` (at a trainer, for gold)."""
    info = deck_info(store)
    where = info["where"]
    play, character = _core._require(store)
    if action == "salvage":  # a learned card you don't want: gold, anywhere but a fight
        if play["mode"] == "combat":
            raise _core.PlayError("Not in the middle of a fight")
        try:
            note = loot_.salvage_card(character, card_id or "")
        except loot_.LootError as exc:
            raise _core.PlayError(str(exc)) from exc
        _core._save_character(store, character)
        store.add_message("power", note, {"deck": action}, play["turn"])
        return deck_info(store)
    if action == "level_upgrade":  # a free upgrade a level gave (anywhere but a fight)
        if play["mode"] == "combat":
            raise _core.PlayError("Not in the middle of a fight")
        if not growth.upgrades_owed(character):
            raise _core.PlayError("You have no free upgrades waiting; levels 2 and 4 of each rank give one")
        try:
            c = cbuild.upgrade(character, card_id or "")
        except cbuild.DeckError as exc:
            raise _core.PlayError(str(exc)) from exc
        rec = cdecks.record(character)
        rec["free_upgrades_used"] = int(rec.get("free_upgrades_used", 0)) + 1
        _core._save_character(store, character)
        store.add_message("power", f"What you have learned sharpens {c['name']}.", {"deck": action}, play["turn"])
        return deck_info(store)
    if action in ("pick", "pass", "swap"):  # card rewards: keep one of three (anywhere but a fight)
        if play["mode"] == "combat":
            raise _core.PlayError("Not in the middle of a fight")
        try:
            if action == "swap":
                crw.swap(character, card_id or "", (left_out or [""])[0])
                note = "You swap a card into your deck."
            else:
                offer_id, _, idx = (card_id or "").partition(":")
                got = crw.take(character, offer_id, int(idx) if action == "pick" and idx.isdigit() else None)
                if got is None:
                    note = "You pass on the cards offered."
                elif got.get("waiting"):
                    note = f"You take {got['name']}. Your deck is full, so it waits among your left-out cards: swap it in on your deck screen."
                else:
                    note = f"You take {got['name']} into your deck."
        except crw.RewardError as exc:
            raise _core.PlayError(str(exc)) from exc
        _core._save_character(store, character)
        store.add_message("power", note, {"deck": action}, play["turn"])
        return deck_info(store)
    if action in ("gimmick", "rider"):  # the hero's gimmick, and a Regalia rider when one is on offer
        if play["mode"] == "combat":
            raise _core.PlayError("Not in the middle of a fight")
        choice = card_id or ""
        if action == "gimmick":
            if choice and choice != "none" and not cgm.get(choice):
                raise _core.PlayError("No such gimmick")
            character["gimmick"] = choice or None
            g = cgm.get(cgm.of_sheet(character))
            note = f"Your deck now turns on {g.name}." if g else "Your deck goes back to plain cards."
        else:
            g = cgm.get(cgm.of_sheet(character))
            if not g or not hasattr(g, "choose"):
                raise _core.PlayError("Your gimmick has no riders to choose")
            try:
                note = f"Your Regalia gains a rider. {g.choose(character, choice)}"
            except ValueError as exc:
                raise _core.PlayError(str(exc)) from exc
        _core._save_character(store, character)
        store.add_message("power", note, {"deck": action}, play["turn"])
        return deck_info(store)
    if not where["edit"]:
        raise _core.PlayError(where["why"])
    try:
        if action == "choose":
            cbuild.set_left_out(character, left_out or [])
            note = "You rework your deck."
        elif action == "camp":
            if not where["camp"]:
                raise _core.PlayError("Camp upgrades come with a long rest")
            c = cbuild.camp_upgrade(character, card_id or "", clk.read(store)["day"])
            note = f"By the campfire you sharpen {c['name']}."
        elif action == "train":  # a trainer shows three cards; the hero keeps one
            if not where["trainer"]:
                raise _core.PlayError("Trainers work at the craft guild of a town or city")
            price = crw.trainer_price(int(character.get("level", 1)))
            if int(character.get("gold", 0)) < price:
                raise _core.PlayError(f"That costs {price} gold")
            character["gold"] = int(character.get("gold", 0)) - price
            crw.offer(character, "trainer")
            note = f"The trainer shows you three ways to fight ({price} gold). Pick one on your deck screen."
        elif action in ("upgrade", "remove"):
            if not where["trainer"]:
                raise _core.PlayError("Trainers work at the craft guild of a town or city")
            price = info["prices"][action]
            if int(character.get("gold", 0)) < price:
                raise _core.PlayError(f"That costs {price} gold")
            c = cbuild.upgrade(character, card_id or "") if action == "upgrade" else cbuild.remove(character, card_id or "")
            character["gold"] = int(character.get("gold", 0)) - price
            note = (
                f"The trainer drills you until {c['name']} comes naturally ({price} gold)."
                if action == "upgrade"
                else f"The trainer helps you unlearn {c['name']} ({price} gold)."
            )
        else:
            raise _core.PlayError("Unknown deck change")
    except cbuild.DeckError as exc:
        raise _core.PlayError(str(exc)) from exc
    _core._save_character(store, character)
    if action != "choose":
        store.add_message("power", note, {"deck": action}, play["turn"])
    store.log_event("deck", {"action": action, "card": card_id})
    return deck_info(store)


def long_rest_ready(store: WorldStore) -> bool:
    """One long rest per game day (a real hour) for each hero's party."""
    play = _core.get_play(store) or {}
    return play.get("long_rest_day") != clk.read(store)["day"]


def short_rest(store: WorldStore, dice: Dice) -> dict[str, Any]:
    """An hour's breather: each of the party rolls a hit die (+CON) to heal and refills
    Focus. Limited uses wait for camp. Twice a day; no DM call."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("You can't rest during a fight")
    if not short_rests_left(store):
        raise _core.PlayError("You've already taken two short rests today; a long rest will set you right")
    parts = _breather(store, play, character, dice)
    day = clk.read(store)["day"]
    used = int(play.get("short_rests", 0)) if play.get("short_rest_day") == day else 0
    play.update(short_rest_day=day, short_rests=used + 1)
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message(
        "rest",
        "You take a short rest. " + ("; ".join(parts) + "." if parts else "Nobody needed it."),
        {"short": True},
        play["turn"],
    )
    store.set_meta("play", play)
    store.log_event("short_rest", {"day": day})
    return _core.view(store)


def _breather(store: WorldStore, play: dict[str, Any], character: dict[str, Any], dice: Dice) -> list[str]:
    """A short rest's healing for the whole party: a hit die (+CON) each, and their technique
    pool back. What each recovered, for the story line."""
    parts = []
    for sheet in (character, *_core._fellows(store, character), *_core._party(store, play)):
        roll = dice.roll(f"1d{int(sheet.get('hit_die') or 8)}")
        con = int(((sheet.get("abilities") or {}).get("CON") or {}).get("mod", 0))
        healed = min(max(1, roll.total + con) * hp_scale(sheet), sheet["max_hp"] - sheet["hp"])
        sheet["hp"] += healed
        regained = abl.short_rest(sheet.setdefault("resources", {}))
        bits = [f"{healed} HP"] if healed else []
        shaken_off = [sheet["lingering"][k]["name"] for k in list(sheet.get("lingering") or {})
                      if sheet["lingering"][k].get("until") == "short"]  # fmt: skip
        cst.rest(sheet, long=False)
        if shaken_off:
            bits.append("shakes off " + ", ".join(shaken_off))
        if regained:
            bits.append(f"{regained} {abl.pool_name(sheet)}")
        if bits:
            parts.append(f"{sheet['name']} recovers {' and '.join(bits)}")
        _core._save_character(store, sheet)
    return parts


# ---- relics (app/play/relics.py) ------------------------------------------------------


def relics_view(store: WorldStore) -> dict[str, Any]:
    play, character = _core._require(store)
    out = rel.view(store, character)
    here = _core._party_hex(store)
    quests = {q.get("relic"): q for q in qst.all_quests(store) if q.get("relic") and q["status"] in ("active", "completed")}
    for r in out["quest"]:
        q = quests.get(r["id"])
        r["quest"] = q["status"] if q else None
        full = rel.quest_relic(store, r["id"]) or {}
        r["guardian_here"] = bool(
            q and q["status"] == "active" and full.get("hex") == here and all(s["done"] for s in q["objectives"][:-1])
        )
        r["guardian"] = full.get("guardian", "")
    play_v = nar.visited(store, play, character)
    out["towns"] = [
        {"id": t["id"], "name": t["name"]}
        for t in store.list_entities("settlement")
        if t["data"].get("hex") and nar.hex_key(t["data"]["hex"]) in play_v and t["data"].get("hex") != here
    ]
    out["mounts"] = [{"id": m["id"], "name": m["name"]} for m in mnt.owned(character) if not m.get("equipped")]
    mine = pty.adventure_of(store, character["id"])
    out["heroes"] = [
        {"id": c["id"], "name": c["name"]}
        for c in store.list_characters()
        if not c.get("companion") and not c.get("dead") and pty.adventure_of(store, c["id"]) != mine
    ]
    return out


def relic_seek(store: WorldStore, relic_id: str) -> dict[str, Any]:
    """Follow a quest relic's legend: a quest the game tracks."""
    play, character = _core._require(store)
    r = rel.quest_relic(store, relic_id)
    if not r:
        raise _core.PlayError("No such relic")
    if rel.has_quest_relic(store, relic_id):
        raise _core.PlayError("Someone has already claimed that relic")
    if any(q.get("relic") == relic_id and q["status"] == "active" for q in qst.all_quests(store)):
        raise _core.PlayError("You're already following that legend")
    steps = []
    town = store.get_entity(r["town_id"] or "")
    if town:
        steps.append(qst.place_step(store, "go", f"Hear the legend in {town['name']}", town))
    poi = store.get_entity(r["poi_id"])
    steps.append(qst.place_step(store, "go", f"Find {r['place']}", poi))
    steps.append({"text": f"Defeat {r['guardian']}, who guards {r['name']}", "done": False, "kind": "guardian"})
    try:
        qst.start(
            store,
            title=f"The legend of {r['name']}",
            giver=town["name"] if town else r["region"],
            summary=r["legend"],
            steps=steps,
            size="large",
            level=max(int(character.get("level", 1)), int(r["level"])),
            turn=play["turn"],
            extra={"relic": relic_id},
        )
    except ValueError as e:
        raise _core.PlayError(str(e)) from e
    store.set_meta("play", play)
    return _core.view(store)


async def relic_guardian(llm: LLMService, dice: Dice, store: WorldStore, relic_id: str) -> dict[str, Any]:
    """Face the guardian of a quest relic, at its resting place, once the legend led you there."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError(_core.fight_busy(play))
    r = rel.quest_relic(store, relic_id)
    q = next((q for q in qst.active(store) if q.get("relic") == relic_id), None)
    if not r or not q:
        raise _core.PlayError("Follow the relic's legend first")
    if r["hex"] != _core._party_hex(store):
        raise _core.PlayError(f"The relic rests at {r['place']}")
    if not all(s["done"] for s in q["objectives"][:-1]):
        raise _core.PlayError("Follow the legend's steps first")
    spec = {
        "name": r["guardian"],
        "threat": "boss",
        "count": 1,
        "description": f"The guardian of {r['name']}.",
        "attack_name": r["guardian_attack"],
        "hp_mult": 2.0,
    }
    fight = _fights._new_card_fight(store, play, character, [spec], dice, foe_level=r["level"])
    fight.battle["relic_guardian"] = relic_id
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message("combat", f"{r['guardian']} rises to guard {r['name']}.", {"relic": relic_id}, play["turn"])
    _fights._open_fight(store, play, character, fight)
    if fight.status != "active":
        await _fights._end_combat(llm, store, play, character, fight, dice)
    return await _fights._finish(llm, store, play, character)


def relic_wear(store: WorldStore, relic_id: str, on: bool) -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    try:
        rel.wear(character, relic_id, on)
    except ValueError as e:
        raise _core.PlayError(str(e)) from e
    _core._save_character(store, character)
    return relics_view(store)


def relic_use(store: WorldStore, power: str, target: str = "") -> dict[str, Any]:
    """Use an uber relic's power."""
    play, character = _core._require(store)
    r = rel.of(character)
    if power not in r["uber"]:
        raise _core.PlayError("You don't have that relic")
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    wait = rel.ready(character, power)
    if wait:
        raise _core.PlayError(f"Its power returns in {max(1, round(wait / 60))} minutes")
    name = next(u["name"] for u in rel.world(store)["uber"] if u["id"] == power)
    if power == "endless_healing":
        heal = max(1, character["max_hp"] // 2)
        character["hp"] = min(character["max_hp"], character["hp"] + heal)
        line = f"You drink from {name} and heal {heal} HP."
    elif power == "endless_mana":
        _rest_powers(store, character)
        line = f"{name} fills you: your limited uses are back."
    elif power == "town_teleport":
        town = store.get_entity(target)
        seen = nar.visited(store, play, character)
        if not town or town["kind"] != "settlement" or nar.hex_key(town["data"].get("hex") or [0, 0]) not in seen:
            raise _core.PlayError("Pick a settlement you have visited")
        end = list(town["data"]["hex"])
        store.set_meta("party", {"hex": end})
        character["location"] = {"settlement_id": town["id"], "hex": end}
        play["grind"] = None
        _story._track_quests(store, play, character, "arrive", hex_=end)
        line = f"You hold up {name}, and step out in {town['name']}."
    elif power == "party_summon":
        line = _summon(store, character, target, name)
    elif power == "mount_swap":
        try:
            line = mnt.ride(store, character, target, owes=False, anywhere=True) + f" {name} called it to you."
        except ValueError as e:
            raise _core.PlayError(str(e)) from e
    else:
        raise _core.PlayError("Unknown power")
    r["used"][power] = time.time()
    play["turn"] += 1
    store.add_message("relic", line, {"relic": power}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return _core.view(store)


def _summon(store: WorldStore, character: dict[str, Any], hero_id: str, name: str) -> str:
    from app.play import adventures as adv

    other = store.get_character(hero_id) if hero_id else None
    if not other or other.get("companion") or other["id"] == character["id"]:
        raise _core.PlayError("Pick another player's hero in this world")
    adventure = pty.adventure_of(store, other["id"])
    if adventure == pty.adventure_of(store, character["id"]):
        raise _core.PlayError(f"{other['name']} is already with you")
    here = _core._party_hex(store)
    with adv.playing(adventure):
        theirs = store.get_meta("play") or {}
        if theirs.get("mode") == "combat":
            raise _core.PlayError(f"{other['name']} is in the middle of a fight")
        store.set_meta("party", {"hex": list(here)})
        theirs["grind"] = None
        store.set_meta("play", theirs)
    return f"You sound {name}, and {other['name']} is drawn to your side."


# ---- Artifacts of Power (app/play/artifacts.py) --------------------------------------------


def _artifacts_on(store: WorldStore) -> None:
    if not addon_on(store, "artifacts_of_power"):
        raise _core.PlayError("This world was made without the Artifacts of Power add-on")


def artifacts_view(store: WorldStore) -> dict[str, Any]:
    _artifacts_on(store)
    _, character = _core._require(store)
    reg = arts.registry(store)
    return {
        **arts.view(character),
        "world": [
            {"boss": e["boss"], "name": e["name"], "slot": e["slot"], "held": e["held"],
             "chance": round(arts.chance(e) * 100, 2), "kills": e["kills"]}  # fmt: skip
            for e in reg.values()
        ],
    }


async def artifact_action(
    llm: LLMService, store: WorldStore, action: str, item_id: str = "", index: int = 0,
    name: str = "", slot: str = "", description: str = "",
) -> dict[str, Any]:  # fmt: skip
    _artifacts_on(store)
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    item = next((i for i in character.get("inventory") or [] if i["id"] == item_id and i.get("artifact")), None)
    try:
        if action == "design":
            made = arts.design(character, name, slot, description)
            line = f"You shape {made['name']}: an artifact of your own, ready to grow with you."
        elif not item:
            raise _core.PlayError("You don't have that artifact")
        elif action == "tier":
            opts = await arts.offer(llm, store, character, item)
            line = f"{item['name']} drinks the essence. Choose how it changes: " + "; ".join(o["name"] for o in opts) + "."
        elif action == "evolve":
            chosen = arts.evolve(item, index)
            line = f"{item['name']} evolves: {chosen['name']}. {chosen['text']}"
        else:
            raise _core.PlayError("No such order")
    except arts.ArtifactError as e:
        raise _core.PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("loot", line, {"artifact": action}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return artifacts_view(store)


async def long_rest(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("You can't rest during a fight")
    if not long_rest_ready(store):
        raise _core.PlayError(
            "You've made camp today already. You can again from tomorrow "
            f"(day {clk.read(store)['day'] + 1}; a game day is an hour of real time)."
        )
    in_town = bool(shop.settlement_here(store))
    meals = [food.rest(character, in_town)]
    for ally in _core._party(store, play):  # companions eat from the hero's pack
        if food.hunger(ally) and (in_town or food.take(character, 1)):
            food.set_hunger(ally, 0)
            meals.append(f"{ally['name']} eats well and is no longer hungry.")
    for fellow in _core._fellows(store, character):
        meals.append(food.rest(fellow, in_town))
    healed = character["max_hp"] - character["hp"]
    character["hp"] = character["max_hp"]
    _rest_powers(store, character)
    cst.rest(character, long=True)
    for ally in (*_core._fellows(store, character), *_core._party(store, play)):
        ally["hp"] = ally["max_hp"]
        _rest_powers(store, ally)
        cst.rest(ally, long=True)
        _core._save_character(store, ally)
    day = clk.read(store)["day"]
    play["long_rest_day"] = day
    play["turn"] += 1
    play["pending_check"] = None
    note = f" and recover {healed} HP" if healed else ""
    fed = " ".join(m for m in meals if m)
    store.add_message(
        "rest",
        f"You make camp and sleep{note}. It's {clk.label(store).lower()}." + (f" {fed}" if fed else ""),
        {"healed": healed},
        play["turn"],
    )
    _core._save_character(store, character)
    store.set_meta("play", play)
    store.log_event("long_rest", {"healed": healed, "day": day})
    await _companion_paths(llm, store, play)
    await _camp_scene(llm, store, play, character)
    return await _fights._finish(llm, store, play, character)


LODGING = 1  # gold per person per day


MAX_PASS_DAYS = 14


async def pass_time(
    llm: LLMService, store: WorldStore, days: int, rng: random.Random | None = None, alone: bool = True
) -> dict[str, Any]:
    """Wait days in a town: rest, heal and let the world move. No DM call.

    The world's clock is everyone's, so this only works when nobody else is in the world.
    """
    play, character = _core._require(store)
    if not alone:
        raise _core.PlayError(
            "Other players have heroes in this world, so you can't skip time: it passes on its own, "
            "a day for every hour of real time."
        )
    if play["mode"] == "combat":
        raise _core.PlayError("You can't wait out a fight")
    days = max(1, min(MAX_PASS_DAYS, int(days)))
    town = shop.settlement_here(store)
    if not town:
        raise _core.PlayError("Pass time in a settlement, where there's a roof and a bed")
    if wld.is_ruined(store, town):
        raise _core.PlayError(f"There's no shelter left in {town['name']}")
    party = _core._party(store, play)
    cost = days * LODGING * (1 + len(party))
    if int(character.get("gold", 0)) < cost:
        raise _core.PlayError(f"Lodging for {days} days costs {cost} gold; you have {character.get('gold', 0)}")
    character["gold"] = int(character["gold"]) - cost
    character["hp"] = character["max_hp"]
    _rest_powers(store, character)
    cst.rest(character, long=True)
    for ally in party:
        ally["hp"] = ally["max_hp"]
        _rest_powers(store, ally)
        cst.rest(ally, long=True)
        _core._save_character(store, ally)
    day = clk.skip_days(store, days)
    play["long_rest_day"] = day
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message(
        "rest",
        f"You spend {days} {'day' if days == 1 else 'days'} in {town['name']} ({cost} gold for lodging). "
        f"Morning of day {day}.",
        {"days": days, "cost": cost},
        play["turn"],
    )
    store.set_meta("play", play)
    store.log_event("pass_time", {"days": days, "day": day})
    clk.new_days(store, days, rng)
    play = _core.get_play(store) or play  # the news may have moved the turn on
    return await _fights._finish(llm, store, play, character)


async def _camp_scene(
    llm: LLMService, store: WorldStore, play: dict[str, Any], character: dict[str, Any]
) -> None:
    """Around the fire: one companion talks. The first time, they bring up their own quest."""
    party = _core._party(store, play)
    if not party:
        return
    for c in party:  # companions who joined before personal quests existed get theirs now
        if not qst.personal_of(store, c["id"]):
            qst.add_personal(store, c, int(character.get("level", 1)))
    hidden = [c for c in party if (q := qst.personal_of(store, c["id"])) and q["status"] == "hidden"]
    if hidden:
        speaker = hidden[0]
    else:
        speaker = party[int(play.get("camp_count", 0)) % len(party)]
    play["camp_count"] = int(play.get("camp_count", 0)) + 1
    quest = qst.personal_of(store, speaker["id"])
    if quest and quest["status"] == "hidden":
        steps = "; ".join(o["text"] for o in quest["objectives"])
        topic = (
            f"{speaker['name']} opens up about their goal ({speaker['companion']['goal']}) and asks the player "
            f"for help with it: {quest['title']} ({steps})."
        )
    else:
        others = [o["name"] for o in party if o["id"] != speaker["id"]]
        topic = (
            f"{speaker['name']} talks about something on their mind: the road so far, their past, or "
            + (f"how they feel about {others[0]}." if others else "what they think of the player.")
        )
    task = (
        f"CAMP SCENE during the long rest. {topic} Keep it short and in their voice, and end on a question "
        "or a pause the player can answer. In 'companions', give their reaction to simply being heard out "
        "(usually 0 or +1)."
    )
    try:
        scene = await dm_camp(llm, store, character, _core._party_hex(store), task, party)
    except LLMError:
        _core.log.warning("The DM couldn't write the camp scene", exc_info=True)
        return
    store.add_message("camp", scene.narration, {"id": speaker["id"], "name": speaker["name"]}, play["turn"])
    _story._react(store, play, scene.companions)
    from app.play.hubs import companions as _cmp

    _cmp.deed(store, play, "camp", "an evening by the fire")
    if quest and quest["status"] == "hidden" and any(c["id"] == speaker["id"] for c in _core._party(store, play)):
        _cmp.goal_chain(store, speaker["id"], int(character.get("level", 1)))  # their goal, as delves
        qst.reveal(store, speaker["id"], play["turn"])
    play["suggestions"] = [f"Answer {speaker['name']}"]
    store.set_meta("play", play)


# ---- gear ------------------------------------------------------------------------------


def _with_gear_notes(character: dict[str, Any] | None) -> dict[str, Any] | None:
    """The sheet for the screen: each worn item's slot, and each accessory's feats."""
    if not character:
        return character
    from app.play.cards import feats

    level = int(character.get("level", 1))
    inv = []
    for item in character.get("inventory") or []:
        extra: dict[str, Any] = {}
        if item.get("equipped") and item.get("kind") in itm.WEARABLE:
            extra["slot"] = itm.slot_of(item)
        if item.get("kind") in feats.OPTIONS:
            extra["feats"] = [{"name": f["name"], "text": f["text"]} for f in feats.of_item(item, level)]
        inv.append({**item, **extra} if extra else item)
    from app.play.cards import abilities as cab

    return {**character, "inventory": inv, "in_fights": cab.describe(character) if character.get("abilities") else []}


def equip(store: WorldStore, item_id: str, on: bool, slot: str | None = None) -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("No time to change gear in the middle of a fight")
    try:
        note = itm.equip(character, item_id, on, slot)
    except ValueError as exc:
        raise _core.PlayError(str(exc)) from exc
    _core._save_character(store, character)
    store.log_event("equip", {"item_id": item_id, "on": on, "note": note})
    return _core.view(store)


async def use_item(
    llm: LLMService, dice: Dice, store: WorldStore, item_id: str
) -> dict[str, Any]:
    play, character = _core._require(store)
    item = next((i for i in character.get("inventory", []) if i["id"] == item_id), None)
    if item is None:
        raise _core.PlayError("You don't have that")
    if item["kind"] != "consumable":
        raise _core.PlayError(
            "You can't use that here; tell the DM what you do with it instead"
        )
    if character["hp"] >= character["max_hp"]:
        raise _core.PlayError("You're already at full health")
    if play["mode"] == "combat" and play.get("combat"):
        raise _core.PlayError("In a fight, use your belt from the fight panel")
    itm.remove_item(character, item_id, 1)
    play["turn"] += 1
    roll = dice.roll(item["heal"])
    healed = min(roll.total * hp_scale(character), character["max_hp"] - character["hp"])
    character["hp"] += healed
    store.add_message(
        "loot",
        f"You {'eat' if item.get('food') else 'drink'} {item['name']}: {roll.detail}{_core._times(character)}, healing {healed} HP.",
        {"roll": roll.to_dict()},
        play["turn"],
    )
    _core._save_character(store, character)
    store.set_meta("play", play)
    return _core.view(store)


def learn_scroll(store: WorldStore, item_id: str) -> dict[str, Any]:
    """Read a technique scroll: its card joins the hero's collection for good."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("No time to study in the middle of a fight")
    try:
        card = loot_.learn(character, item_id)
    except loot_.LootError as exc:
        raise _core.PlayError(str(exc)) from exc
    _core._save_character(store, character)
    store.add_message("power", f"You study the scroll and learn {card['name']}: a new card for your deck.", {"card": card["id"]}, play["turn"])
    return _core.view(store)


def salvage_item(store: WorldStore, item_id: str, into: str = "gold") -> dict[str, Any]:
    """Break down gear or a scroll for gold, or gear for crafting materials."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    try:
        note = loot_.salvage(store, character, item_id, into)
    except loot_.LootError as exc:
        raise _core.PlayError(str(exc)) from exc
    _core._save_character(store, character)
    store.add_message("loot", note, {}, play["turn"])
    return _core.view(store)


def drop_item(store: WorldStore, item_id: str) -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    try:
        gone = itm.remove_item(character, item_id, 10**6)
    except ValueError as exc:
        raise _core.PlayError(str(exc)) from exc
    store.add_message("loot", f"You leave {_town._count(gone)} behind.", {}, play["turn"])
    _core._save_character(store, character)
    return _core.view(store)


# ---- quests ------------------------------------------------------------------------


# ---- subclasses -------------------------------------------------------------------


def subclass_options(store: WorldStore) -> dict[str, Any]:
    """The subclasses the hero could take now (or has), with their abilities' numbers."""
    from app.characters.book import described, tier_cap

    _, character = _core._require(store)
    klass = _class_of(store, character)
    ruleset = pw.ruleset_of(store, character)
    return {
        "due": sub_.due(character),
        "level": sub_.SUBCLASS_LEVEL,
        "hero_level": sub_.SUBCLASS_HERO_LEVEL,
        "class": {"id": character["class"]["id"], "name": character["class"]["name"]},
        "current": character.get("subclass"),
        "max_tier": tier_cap(klass.get("data", {}).get("role", "martial")),
        "effects": list(abl.EFFECTS),
        "conditions": list(abl.RIDER_CONDITIONS),
        "subclasses": [
            {
                "id": s["id"],
                "name": s["name"],
                "description": s["data"].get("description", ""),
                "features": s["data"].get("features", []),
                "abilities": described(klass, s["data"].get("abilities") or [], ruleset),
            }
            for s in sub_.subclasses_of(store, character["class"]["id"])
        ],
    }


async def subclass_draft(llm: LLMService, store: WorldStore, concept: str) -> dict[str, Any]:
    from app.characters.book import described

    _, character = _core._require(store)
    try:
        form = await sub_.draft(llm, store, character["class"]["id"], concept)
    except sub_.SubclassError as e:
        raise _core.PlayError(str(e)) from e
    form["abilities"] = described(_class_of(store, character), form["abilities"], pw.ruleset_of(store, character))
    return form


def choose_subclass(store: WorldStore, subclass_id: str | None, form: dict[str, Any] | None) -> dict[str, Any]:
    """Take a subclass: an existing one by id, or a new one from the player's form. No model call."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Finish the fight first")
    if not sub_.due(character):
        raise _core.PlayError(
            f"{character['name']} already follows the {character['subclass']['name']}"
            if character.get("subclass")
            else f"Subclasses open at level {sub_.SUBCLASS_HERO_LEVEL}"
        )
    try:
        if form is not None:
            subclass_id = sub_.save(store, character["class"]["id"], form)["id"]
        if not subclass_id:
            raise sub_.SubclassError("Pick a subclass or make one")
        chosen = sub_.choose(store, character, subclass_id)
    except sub_.SubclassError as e:
        raise _core.PlayError(str(e)) from e
    learned = abl.refresh_powers(character, pw.progression_of(store, character), pw.ruleset_of(store, character))
    play["turn"] += 1
    gains = "".join(f" You gain {x['name']}." for x in chosen["data"].get("features", []) + learned)
    store.add_message(
        "level",
        f"{character['name']} takes up the path of the {chosen['name']}.{gains}",
        {"subclass": character["subclass"], "powers": [p["name"] for p in learned]},
        play["turn"],
    )
    _core._save_character(store, character)
    store.set_meta("play", play)
    store.log_event("subclass_chosen", {"id": character["id"], "subclass": chosen["id"]})
    return _core.view(store)
