"""Towns: pets, renown, squires, mounts, shops, companions, standing.

Part of the play session (see ``app.play.session``, which re-exports every name)."""

from __future__ import annotations

import random
import uuid
from typing import Any
from app.llm.structured import LLMService
from app.play import track as trk
from app.play import clock as clk
from app.play import companion as comp
from app.play import quests as qst
from app.play import renown as ren
from app.play import reputation as rep_
from app.play import squires as sq_
from app.play import shop
from app.play import world as wld
from app.play import parties as pty
from app.play import rations as food
from app.play import pets as pet_
from app.play import mounts as mnt
from app.play import upkeep as upkeep_
from app.play.dm import check_modifier
from app.rules import items as itm
from app.rules.dice import Dice
from app.storage.world_store import ADVENTURE, WorldStore
from app.play.hubs import core as _core


# ---- pets (app/play/pets.py) -----------------------------------------------------------


def pets_view(store: WorldStore) -> dict[str, Any]:
    _, character = _core._require(store)
    here = _core._party_hex(store)
    town = shop.settlement_here(store)
    owned = {p["species"] for p in (character.get("pets") or {}).get("owned") or []}
    return {
        "pets": pet_.view(character),
        "max_owned": pet_.MAX_OWNED,
        "wild": [
            {"name": a["name"], "description": a.get("description", ""), "tier": int(a.get("tier", 1)),
             "temperament": a.get("temperament", ""), "dc": pet_.tame_dc(a),
             "knack": pet_.KNACKS[pet_.knack_of(a["name"], a.get("description", ""))]["text"], "owned": a["name"] in owned}  # fmt: skip
            for a in pet_.animals_here(store, here)
        ],
        "seller": pet_.seller(store, town, clk.read(store)["day"]) if town else [],
        "town": town["name"] if town else None,
        "rations": food.rations_in(character),
        "tame_food": pet_.TAME_FOOD,
    }


def pet_tame(store: WorldStore, dice: Dice, animal_name: str) -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    animal = next((a for a in pet_.animals_here(store, _core._party_hex(store)) if a["name"].lower() == animal_name.lower()), None)
    if not animal:
        raise _core.PlayError("No such animal lives here")
    if len(pet_.of(character)["owned"]) >= pet_.MAX_OWNED:
        raise _core.PlayError(f"You can keep {pet_.MAX_OWNED} pets. Let one go first.")
    if food.take(character, pet_.TAME_FOOD) < pet_.TAME_FOOD:
        raise _core.PlayError("You need a ration to tempt it")
    dc = pet_.tame_dc(animal)
    d20 = dice.roll("1d20").total
    mod = check_modifier(character, "Animal Handling")
    play["turn"] += 1
    if d20 + mod >= dc:
        pet = pet_.make(animal, "tamed")
        pet_.adopt(character, pet)
        line = f"You hold out a ration and wait. The {animal['name']} creeps closer, eats, and stays. (Animal Handling {d20}{mod:+d} vs DC {dc}: tamed.)"
    else:
        line = f"The {animal['name']} snatches the ration and is gone. (Animal Handling {d20}{mod:+d} vs DC {dc}.)"
    store.add_message("pet", line, {"tame": animal["name"]}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return _core.view(store)


def pet_buy(store: WorldStore, sale_id: str) -> dict[str, Any]:
    play, character = _core._require(store)
    town = shop.settlement_here(store)
    sale = next((x for x in (pet_.seller(store, town, clk.read(store)["day"]) if town else []) if x["id"] == sale_id), None)
    if not sale:
        raise _core.PlayError("That animal is no longer for sale")
    if int(character.get("gold", 0)) < sale["price"]:
        raise _core.PlayError(f"It costs {sale['price']} gold")
    pet = pet_.make(sale["animal"], "bought")
    try:
        pet_.adopt(character, pet)
    except ValueError as e:
        raise _core.PlayError(str(e)) from e
    character["gold"] = int(character["gold"]) - sale["price"]
    play["turn"] += 1
    store.add_message("pet", f"You buy a {pet['species']} in {town['name']} for {sale['price']} gold.", {"bought": pet["id"]}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return _core.view(store)


def pet_manage(store: WorldStore, pet_id: str, action: str, name: str = "") -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    try:
        if action == "activate":
            pet_.set_active(character, pet_id)
        elif action == "rest":
            pet_.set_active(character, None)
        elif action == "release":
            gone = pet_.release(character, pet_id)
            store.add_message("pet", f"You let {gone['name']} go.", {}, play["turn"])
        elif action == "rename":
            pet_.rename(character, pet_id, name)
        else:
            raise _core.PlayError("Unknown pet action")
    except ValueError as e:
        raise _core.PlayError(str(e)) from e
    _core._save_character(store, character)
    return pets_view(store)


# ---- renown and squires (app/play/renown.py, app/play/squires.py) -----------------------


def renown_view(store: WorldStore) -> dict[str, Any]:
    _, character = _core._require(store)
    regions = {r["id"]: r for r in store.list_entities("region")}
    here = ren.region_here(store)
    town = shop.settlement_here(store)
    return {
        **ren.view(character, regions, here["id"] if here else None),
        "squire": sq_.view(character),
        "chronicle": trk.view(character),
        "streak": int(_core._require(store)[0].get("story_streak", 0)),
        "town": town["name"] if town else None,
        "hire_cost": sq_.HIRE_COST,
        "wage": sq_.WAGE,
        "errands": sq_.ERRANDS,
        "ration_price": sq_.RATION_PRICE,
        "pack": [i for i in character.get("inventory", []) if not i.get("equipped")],
        "can_draft": bool(sq_.ready_to_promote(character) and town and pty.companion_room(store, ADVENTURE.get()) > 0),
    }


def renown_buy(store: WorldStore, buff: str) -> dict[str, Any]:
    play, character = _core._require(store)
    region = ren.region_here(store)
    if not region:
        raise _core.PlayError("Stand in a region to call on its favour")
    try:
        new = ren.buy(character, region["id"], buff)
    except ValueError as e:
        raise _core.PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message(
        "renown",
        f"{region['name']} remembers you: {ren.BUFFS[buff]['label']} rank {new} ({ren.describe(buff, new)} here).",
        {"region_id": region["id"], "buff": buff, "rank": new},
        play["turn"],
    )
    _core._save_character(store, character)
    store.set_meta("play", play)
    return renown_view(store)


def squire_action(store: WorldStore, action: str, item_id: str = "", qty: int = 0) -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    try:
        if action == "hire":
            if not town:
                raise _core.PlayError("Hire a squire in a town")
            name, people = sq_.name_for(store, town)
            sq = sq_.hire(character, name, people, town, int(clk.read(store)["day"]))
            line = f"{sq['name']}, a young {people} of {town['name']}, takes your coin and shoulders a pack."
        elif action == "dismiss":
            line = f"{sq_.dismiss(character)} bows, and heads home."
        elif action == "give":
            got = sq_.give(character, item_id, qty or None)
            line = f"{character['squire']['name']} takes {got['name']}" + (f" ×{got['qty']}" if got["qty"] > 1 else "") + "."
        elif action == "take":
            got = sq_.take(character, item_id, qty or None)
            line = f"You take {got['name']}" + (f" ×{got['qty']}" if got["qty"] > 1 else "") + " back."
        elif action in sq_.ERRANDS:
            sq_.send(character, action, qty)
            mins = sq_.ERRAND_SECONDS // 60
            line = f"{character['squire']['name']} sets off: {sq_.ERRANDS[action].lower()}. Back in about {mins} minutes."
        else:
            raise _core.PlayError("No such order")
    except sq_.SquireError as e:
        raise _core.PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("squire", line, {"action": action}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return renown_view(store)


async def squire_promote(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    """A seasoned squire asks to join as a companion: the DM writes them up, and they wait to
    be recruited like anyone found in town."""
    play, character = _trading(store)
    if not sq_.ready_to_promote(character):
        raise _core.PlayError(f"Your squire needs {sq_.PROMOTE_AFTER} errands behind them first")
    if pty.companion_room(store, ADVENTURE.get()) < 1:
        raise _core.PlayError(f"Your party is full: {pty.MAX_SIZE} at most, companions included")
    town = shop.settlement_here(store)
    if not town:
        raise _core.PlayError("Talk it over in a town")
    sq = character["squire"]
    if sq["pack"]:
        raise _core.PlayError("Take your things from their pack first")
    story = f"hired in {sq['from']}, ran {sq['errands']} errands for the player and carried their pack on the road."
    candidate = await comp.draft_companion(llm, store, character, town, known={"name": sq["name"], "people": sq["people"], "story": story})
    old = play.get("candidate_id")
    if old:
        store.delete_character(old)
    play["candidate_id"] = candidate["id"]
    character.pop("squire", None)
    play["turn"] += 1
    store.add_message("squire", f"{sq['name']} asks to fight beside you as an equal. Recruit them to say yes.", {"candidate": candidate["id"]}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return _core.view(store)


# ---- mounts (app/play/mounts.py) ---------------------------------------------------------


def mounts_view(store: WorldStore) -> dict[str, Any]:
    play, character = _core._require(store)
    town = shop.settlement_here(store)
    towns = {t["id"]: t["name"] for t in store.list_entities("settlement")}
    lair = mnt.mythic_at(store, _core._party_hex(store))
    won = (store.get_world_meta("mythic_won") or {}).get(lair["id"], []) if lair else []
    return {
        "mounts": [
            {**m, "stable": towns.get(m.get("stabled_at") or "", None), "sell": mnt.sell_price(m),
             "rent": mnt.RENT.get(m["rarity"], 2) if m.get("stabled_at") else 0}  # fmt: skip
            for m in mnt.owned(character)
        ],
        "horns": [i for i in character.get("inventory") or [] if i.get("kind") == "horn"],
        "pace": mnt.speed([character, *_core._fellows(store, character)]),
        "town": town["name"] if town else None,
        "stable_here": mnt.has_stable(town),
        "for_sale": mnt.stablemaster(town, clk.read(store)["day"]) if mnt.has_stable(town) else [],
        "owed": upkeep_.owes(character),
        "mythic": {**lair, "won": character["id"] in won} if lair else None,
        "mythic_known": [{k: m[k] for k in ("name", "region", "level", "hex")} for m in mnt.mythic_lairs(store)],
    }


def mount_action(store: WorldStore, action: str, mount_id: str = "") -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    try:
        if action == "ride":
            line = mnt.ride(store, character, mount_id, owes=upkeep_.owes(character) > 0)
        elif action == "dismount":
            mnt.dismount(character)
            line = "You go on foot."
        elif action == "stable":
            line = mnt.stable(store, character, mount_id)
        elif action == "buy":
            sale = next((m for m in mnt.stablemaster(town, clk.read(store)["day"]) if m["id"] == mount_id), None) if town else None
            if not sale:
                raise ValueError("That mount is no longer for sale")
            if int(character.get("gold", 0)) < sale["price"]:
                raise ValueError(f"It costs {sale['price']} gold")
            character["gold"] = int(character["gold"]) - sale["price"]
            bought = {**sale, "id": uuid.uuid4().hex[:10]}
            line = f"You buy {bought['name']} for {sale['price']} gold. " + mnt.take_in(store, character, bought, _core._party_hex(store))
        elif action == "sell":
            if not mnt.has_stable(town):
                raise ValueError("Only a stablemaster buys mounts")
            m = next((x for x in mnt.owned(character) if x["id"] == mount_id), None)
            if not m:
                raise ValueError("You don't have that mount")
            if m.get("mythic"):
                raise ValueError("A mythic mount is bound to you: it won't go to anyone else")
            price = mnt.sell_price(m)
            itm.remove_item(character, m["id"])
            character["gold"] = int(character.get("gold", 0)) + price
            line = f"You sell {m['name']} for {price} gold."
        elif action == "horn":
            horn = next((i for i in character.get("inventory") or [] if i["id"] == mount_id and i.get("kind") == "horn"), None)
            if not horn:
                raise ValueError("You don't have that horn")
            itm.remove_item(character, horn["id"])
            beast = mnt.make(horn["rarity"], random.Random())
            line = f"You blow the horn, and {beast['name'].lower()} answers. " + mnt.take_in(store, character, beast, _core._party_hex(store))
        else:
            raise ValueError("Unknown action")
    except ValueError as e:
        raise _core.PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("mount", line, {}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return _core.view(store)


# ---- shops -----------------------------------------------------------------------------


def _trading(store: WorldStore) -> tuple[dict[str, Any], dict[str, Any]]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("The shops are shut while you're fighting for your life")
    return play, character


def shop_view(store: WorldStore) -> dict[str, Any]:
    _, character = _trading(store)
    try:
        return shop.view(store, character)
    except shop.ShopError as exc:
        raise _core.PlayError(str(exc)) from exc


def shop_trade(
    store: WorldStore, action: str, item_id: str, qty: int = 1
) -> dict[str, Any]:
    play, character = _trading(store)
    try:
        if action == "buy":
            done = shop.buy(store, character, item_id, qty)
            text = f"You buy {_count(done['item'])} for {done['cost']} gold."
        else:
            done = shop.sell(store, character, item_id, qty)
            text = f"You sell {_count(done['item'])} for {done['earned']} gold."
    except ValueError as exc:  # ShopError is a ValueError
        raise _core.PlayError(str(exc)) from exc
    store.add_message("trade", text, {"action": action}, play["turn"])
    store.log_event(
        "trade",
        {"action": action, "item": done["item"]["name"], "qty": done["item"]["qty"]},
    )
    _core._save_character(store, character)
    return {"state": _core.view(store), "shop": shop.view(store, character)}


def shop_haggle(store: WorldStore, dice: Dice) -> dict[str, Any]:
    """A Persuasion roll for a better price today. No model call: the dice decide."""
    play, character = _trading(store)
    try:
        here = shop.get_shop(store)
        day = int((store.get_meta("clock") or {}).get("day", 1))
        if (here.get("haggle") or {}).get("day") == day:
            raise shop.ShopError("You've already haggled here today")
        bonus = shop.haggle_bonus(store, character)
        roll = dice.d20(bonus)
        done = shop.haggle(store, character, roll)
    except ValueError as exc:
        raise _core.PlayError(str(exc)) from exc
    pct = round(abs(1 - done["factor"]) * 100)
    verdict = "Success" if done["success"] else "Failure"
    outcome = (
        f"{here['keeper'] or 'The trader'} knocks {pct}% off for the rest of the day."
        if done["success"]
        else f"{here['keeper'] or 'The trader'} takes offence: prices are {pct}% higher today."
    )
    check = {"skill": "persuasion", "label": "Persuasion", "dc": shop.HAGGLE_DC, "reason": "haggle", "mode": "normal", "modifier": bonus}
    play["turn"] += 1
    store.add_message(
        "roll",
        f"Persuasion check (DC {shop.HAGGLE_DC}) to haggle: {roll.detail}. {verdict}. {outcome}",
        {"roll": roll.to_dict(), "check": check, "success": done["success"], "natural": done["natural"], "note": outcome},
        play["turn"],
    )
    store.set_meta("play", play)
    store.log_event("haggle", {"total": roll.total, "factor": done["factor"]})
    return {"state": _core.view(store), "shop": shop.view(store, character)}


async def shop_specials(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    _, character = _trading(store)
    try:
        await shop.write_specials(llm, store)
        return shop.view(store, character)
    except shop.ShopError as exc:
        raise _core.PlayError(str(exc)) from exc


def _count(item: dict[str, Any]) -> str:
    return f"{item['qty']} × {item['name']}" if item["qty"] > 1 else item["name"]


# ---- companions -----------------------------------------------------------------------


async def find_companion(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    """Look for someone in this settlement willing to join you."""
    play, character = _trading(store)
    if pty.companion_room(store, ADVENTURE.get()) < 1:
        raise _core.PlayError(f"Your party is full: {pty.MAX_SIZE} at most, companions included")
    settlement = shop.settlement_here(store)
    if not settlement:
        raise _core.PlayError("Look for companions in a settlement")
    if wld.is_ruined(store, settlement):
        raise _core.PlayError(f"{settlement['name']} is in ruins. No one here is looking for work.")
    if rep_.town_standing(store, settlement) <= rep_.NO_RECRUITS_AT:
        raise _core.PlayError(
            f"No one in {settlement['name']} wants to travel with you. Mend your reputation here first."
        )
    old = play.get("candidate_id")
    candidate = await comp.draft_companion(llm, store, character, settlement)
    if old:
        store.delete_character(old)
    play["candidate_id"] = candidate["id"]
    store.set_meta("play", play)
    store.log_event(
        "companion_candidate", {"id": candidate["id"], "name": candidate["name"]}
    )
    return _core.view(store)


def recruit(store: WorldStore) -> dict[str, Any]:
    play, character = _trading(store)
    cid = play.get("candidate_id")
    candidate = store.get_character(cid) if cid else None
    if not candidate:
        raise _core.PlayError("There's no one waiting to join you")
    if pty.companion_room(store, ADVENTURE.get()) < 1:
        raise _core.PlayError(f"Your party is full: {pty.MAX_SIZE} at most, companions included")
    candidate["companion"]["status"] = "active"
    candidate["companion"]["joined_day"] = (store.get_meta("clock") or {}).get("day", 1)
    candidate["hp"] = candidate["max_hp"]
    for other in _core._party(store, play):  # they size each other up
        candidate["companion"].setdefault("bonds", {})[other["id"]] = comp.initial_bond(candidate, other)
        other["companion"].setdefault("bonds", {})[cid] = comp.initial_bond(other, candidate)
        _core._save_character(store, other)
    _core._save_character(store, candidate)
    qst.add_personal(store, candidate, int(character.get("level", 1)))
    play["companions"] = [*play.get("companions", []), cid]
    play["candidate_id"] = None
    party = pty.party_of(store, character["id"])
    if party and character["id"] != party["id"]:  # they leave with whoever recruited them
        parties = store.list_parties()
        brought = parties[party["id"]].setdefault("brought", {})
        brought[character["id"]] = [*brought.get(character["id"], []), cid]
        store.save_parties(parties)
    play["turn"] += 1
    store.add_message(
        "companion_joined",
        f"{candidate['name']} joins your party.",
        {"id": cid},
        play["turn"],
    )
    store.add_message(
        "companion",
        candidate["companion"]["pitch"],
        {"name": candidate["name"], "id": cid},
        play["turn"],
    )
    store.set_meta("play", play)
    store.log_event("companion_joined", {"id": cid, "name": candidate["name"]})
    return _core.view(store)


def part_ways(store: WorldStore, companion_id: str | None = None) -> dict[str, Any]:
    """Turn down the candidate, or ask a companion to leave."""
    play, _ = _trading(store)
    if companion_id is None or companion_id == play.get("candidate_id"):
        cid = play.get("candidate_id")
        if not cid:
            raise _core.PlayError("There's no one waiting to join you")
        store.delete_character(cid)
        play["candidate_id"] = None
        store.set_meta("play", play)
        return _core.view(store)
    if companion_id not in play.get("companions", []):
        raise _core.PlayError("They aren't travelling with you")
    c = store.get_character(companion_id)
    play["companions"] = [x for x in play["companions"] if x != companion_id]
    play["turn"] += 1
    if c:
        c["companion"]["status"] = "parted"
        _core._save_character(store, c)
        qst.drop_personal(store, companion_id, play["turn"])
        store.add_message(
            "companion_left",
            f"You part ways with {c['name']}.",
            {"id": companion_id},
            play["turn"],
        )
    store.set_meta("play", play)
    store.log_event("companion_parted", {"id": companion_id})
    return _core.view(store)


def standings(store: WorldStore) -> list[dict[str, Any]]:
    _, character = _core._require(store)
    day = int((store.get_meta("clock") or {}).get("day", 1))
    level = int(character.get("level", 1))
    titled = {t["id"]: t["title"] for t in rep_.titles(store)}
    wanted = {w["id"] for w in rep_.wanted_by(store)}
    rows = rep_.all_standings(store)
    for r in rows:
        r["title"] = titled.get(r["id"])
        r["wanted"] = r["id"] in wanted
        r["fine"] = rep_.fine_terms(store, r["id"], level, day)
    return rows


def pay_fine(store: WorldStore, entity_id: str) -> dict[str, Any]:
    """Buy back some goodwill from a town or faction. Gold only: no model call."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Settle the fight first")
    day = int((store.get_meta("clock") or {}).get("day", 1))
    level = int(character.get("level", 1))
    terms = rep_.fine_terms(store, entity_id, level, day)
    if terms and terms["ready"] and terms["cost"] > int(character.get("gold", 0)):
        raise _core.PlayError(f"The fine is {terms['cost']} gold; you have {character.get('gold', 0)}")
    try:
        paid = rep_.pay_fine(store, entity_id, level, day)
    except ValueError as exc:
        raise _core.PlayError(str(exc)) from exc
    character["gold"] = int(character["gold"]) - paid["cost"]
    entity = store.get_entity(entity_id)
    play["turn"] += 1
    store.add_message(
        "reputation",
        f"You pay {entity['name']} a fine of {paid['cost']} gold. They think a little better of you.",
        {"change": 1, "id": entity_id, "fine": paid["cost"]},
        play["turn"],
    )
    _core._save_character(store, character)
    store.set_meta("play", play)
    store.log_event("fine", {"id": entity_id, "cost": paid["cost"]})
    return {"state": _core.view(store), "standing": standings(store)}
