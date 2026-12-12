"""Holdings: manpower, building, guilds, armies and ships.

Part of the play session (see ``app.play.session``, which re-exports every name)."""

from __future__ import annotations

import random
from typing import Any
from app.llm.structured import LLMService
from app.play import clock as clk
from app.play import armies as arm
from app.play import chronicle as chron
from app.play import ships as ships_
from app.play import building as bld
from app.play import guilds as gld
from app.play import manpower as mp_
from app.worldgen.settings import addon_on
from app.play import renown as ren
from app.play import reputation as rep_
from app.play import shop
from app.play.dm import RepChange, check_modifier
from app.rules.dice import Dice
from app.storage.world_store import WorldStore
from app.play.hubs import core as _core
from app.play.hubs import travel as _travel


# ---- manpower (app/play/manpower.py) ----------------------------------------------------


def _manpower_on(store: WorldStore) -> None:
    from app.worldgen.settings import addon_on

    if not addon_on(store, "manpower"):
        raise _core.PlayError("This world was made without the Manpower and armies add-on")


def manpower_view(store: WorldStore) -> dict[str, Any]:
    _manpower_on(store)
    play, character = _core._require(store)
    town = shop.settlement_here(store)
    day = int(clk.read(store)["day"])
    people = [
        {"id": n["id"], "name": n["name"], "role": n["data"].get("role", ""),
         "affinity": int(rep_.standing(store, n["id"])["affinity"])}  # fmt: skip
        for n in store.list_entities("npc")
        if town and n["data"].get("settlement_id") == town["id"] and n["data"].get("status") != "dead"
    ]
    leaders = {x["id"] for x in mp_.of(character)["leaders"]}
    return {
        **mp_.view(character, _core._party(store, play), town, day),
        "captives": (play.get("captives") or {}).get("names") or [],
        "people_here": [dict(p, leads=p["id"] in leaders, willing=p["affinity"] >= mp_.CONVINCE_AT) for p in people],
        "convince_at": mp_.CONVINCE_AT,
    }


def manpower_action(store: WorldStore, action: str, n: int = 0, job: str = "") -> dict[str, Any]:
    _manpower_on(store)
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    day = int(clk.read(store)["day"])
    m = mp_.of(character)
    m.setdefault("day", day)
    try:
        if action in ("recruit", "mercs"):
            if not town:
                raise _core.PlayError("Recruit in a town")
            got = mp_.recruit(character, town, day, n or 1, mercs=action == "mercs")
            line = f"{got} {'mercenaries sign' if action == 'mercs' else 'people of ' + town['name'] + ' sign'} on with you."
        elif action == "free":
            names = (play.get("captives") or {}).get("names") or []
            if not names:
                raise _core.PlayError("You hold no captives")
            stayed = mp_.free_captives(character, len(names), random.Random())
            play["captives"] = None
            line = f"You cut the captives loose. {stayed} of {len(names)} choose to stay and work for you."
        elif action == "assign":
            got = mp_.assign(character, job, n, _core._party_hex(store), len(_core._party(store, play)))
            line = f"{got} of your people now work at {mp_.JOBS[job].lower()}."
        elif action in ("dismiss", "dismiss_mercs"):
            got = mp_.dismiss(character, n or 1, mercs=action == "dismiss_mercs")
            line = f"You let {got} {'mercenaries' if action == 'dismiss_mercs' else 'people'} go."
        elif action == "collect":
            got_items = mp_.collect(store, character)
            if not got_items:
                raise _core.PlayError("The stores are empty")
            line = "You take in your people's stores."
        else:
            raise _core.PlayError("No such order")
    except mp_.ManpowerError as e:
        raise _core.PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("manpower", line, {"action": action}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return manpower_view(store)


def manpower_convince(store: WorldStore, dice: Dice, npc_id: str) -> dict[str, Any]:
    """Ask a named NPC who likes you to lead some of your people (Persuasion)."""
    _manpower_on(store)
    play, character = _core._require(store)
    town = shop.settlement_here(store)
    npc = store.get_entity(npc_id)
    if not npc or not town or npc["data"].get("settlement_id") != town["id"]:
        raise _core.PlayError("They aren't here")
    affinity = int(rep_.standing(store, npc_id)["affinity"])
    if affinity < mp_.CONVINCE_AT:
        raise _core.PlayError(f"{npc['name']} doesn't know you well enough to follow you")
    asked = mp_.of(character).setdefault("asked", {})
    day = int(clk.read(store)["day"])
    if asked.get(npc_id) == day:
        raise _core.PlayError(f"{npc['name']} wants a day to think it over")
    asked[npc_id] = day
    dc = max(5, mp_.CONVINCE_DC - (affinity - mp_.CONVINCE_AT) // 5)
    d20 = dice.roll("1d20").total
    mod = check_modifier(character, "Persuasion")
    play["turn"] += 1
    if d20 + mod >= dc:
        try:
            mp_.add_leader(character, npc)
        except mp_.ManpowerError as e:
            raise _core.PlayError(str(e)) from e
        line = f"{npc['name']} agrees to lead for you. (Persuasion {d20}{mod:+d} vs DC {dc}.)"
    else:
        line = f"{npc['name']} hears you out, but isn't ready to leave their life here. (Persuasion {d20}{mod:+d} vs DC {dc}.)"
    store.add_message("manpower", line, {"npc": npc_id}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return manpower_view(store)


# ---- building (app/play/building.py) ------------------------------------------------------


def _building_on(store: WorldStore) -> None:
    if not addon_on(store, "building"):
        raise _core.PlayError("This world was made without the Building and guilds add-on")


def building_view(store: WorldStore) -> dict[str, Any]:
    _building_on(store)
    _, character = _core._require(store)
    return {
        **bld.view(store, character, shop.settlement_here(store), _core._party_hex(store)),
        "pack": [i for i in character.get("inventory", []) if not i.get("equipped") and not i.get("bound")],
    }


def building_action(
    store: WorldStore, action: str, kind: str = "", building_id: str = "", name: str = "", item_id: str = "", markup: float = 1.0
) -> dict[str, Any]:
    _building_on(store)
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    holding = bld.at(store, town["id"], character["id"]) if town else None
    try:
        if action == "found":
            if town:
                raise _core.PlayError("Found a village out in the open, not inside a settlement")
            h = bld.found(store, character, _core._party_hex(store), name)
            store.set_lore_discovered(h["settlement_id"])
            line = f"You drive the first stake: {h['name']} is founded."
        elif action == "plot":
            if not town:
                raise _core.PlayError("Buy a plot in a town")
            h = bld.buy_plot(store, character, town)
            line = f"You buy a plot of land in {town['name']}."
        elif action in ("build", "upgrade"):
            if not holding:
                raise _core.PlayError("Stand in your village or on your plot to build")
            b = bld.start(store, character, holding, kind, building_id if action == "upgrade" else "")
            line = f"Work begins on {b['name']} (level {b['work']['to']}): done in {b['work']['until'] - int(clk.read(store)['day'])} day(s)."
        elif action in ("stock", "unstock", "price"):
            if not holding:
                raise _core.PlayError("Stand in your village or on your plot")
            if action == "stock":
                got = bld.stock(character, holding, building_id, item_id)
                line = f"You put {got['name']} on the shelves."
            elif action == "unstock":
                got = bld.unstock(character, holding, building_id, item_id)
                line = f"You take {got['name']} back off the shelves."
            else:
                m = bld.set_markup(holding, building_id, markup)
                line = f"Prices set at {round(m * 100)}% of their worth."
            bld._save(store, holding)
        elif action == "collect":
            if not holding:
                raise _core.PlayError("Stand in your village to take from its store")
            n = bld.collect(character, holding)
            if not n:
                raise _core.PlayError("The store is empty")
            bld._save(store, holding)
            line = f"You take {n} rations from the store."
        else:
            raise _core.PlayError("No such order")
    except bld.BuildError as e:
        raise _core.PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("building", line, {"action": action}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return building_view(store)


# ---- guilds and cities (app/play/guilds.py) ------------------------------------------------


def guild_view(store: WorldStore) -> dict[str, Any]:
    _building_on(store)
    _, character = _core._require(store)
    return {
        **gld.view(store, character, shop.settlement_here(store)),
        "pack": [i for i in character.get("inventory", []) if not i.get("equipped") and not i.get("bound")],
        "idle_people": mp_.idle(character) if character.get("manpower") else 0,
        "manpower_on": addon_on(store, "manpower"),
    }


def guild_action(
    store: WorldStore, action: str, name: str = "", target: str = "", n: int = 0, rank: str = ""
) -> dict[str, Any]:
    _building_on(store)
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    day = int(clk.read(store)["day"])
    g = gld.of_hero(store, character["id"])
    try:
        if action == "found":
            town = shop.settlement_here(store)
            if not town:
                raise _core.PlayError("Found a guild in a town")
            g = gld.found(store, character, name, town)
            line = f"You found the guild {g['name']} in {town['name']}."
        elif action == "join":
            g = gld.join(store, character, target)
            line = f"You join {g['name']} as a recruit."
        else:
            if not g:
                raise _core.PlayError("You aren't in a guild")
            if action == "leave":
                gone = gld.leave(store, g, character["id"])
                line = f"You leave {g['name']}." + (" With no one left, it is no more." if gone else "")
                g = None if gone else g
            elif action == "invite":
                hero = store.get_character(target)
                if not hero:
                    raise _core.PlayError("No such hero")
                gld.invite(store, g, character["id"], hero)
                line = f"You invite {hero['name']} to {g['name']}."
            elif action == "rank":
                gld.set_rank(g, character["id"], target, rank)
                line = f"{g['members'][target]['name']} is now {rank}."
            elif action == "deposit":
                line = f"You put {gld.deposit_gold(g, character, n)} gold in the guild bank."
            elif action == "withdraw":
                line = f"You take {gld.withdraw_gold(g, character, n)} gold from the guild bank."
            elif action == "vault_in":
                line = f"You leave {gld.vault_in(g, character, target)['name']} in the guild vault."
            elif action == "vault_out":
                line = f"You take {gld.vault_out(g, character, target)['name']} from the guild vault."
            elif action == "donate":
                if not addon_on(store, "manpower"):
                    raise _core.PlayError("This world has no manpower add-on")
                line = f"You give {gld.donate_people(g, character, n)} of your people to the guild."
            elif action == "quest":
                done = gld.do_quest(store, g, character, target)
                lost = f" {done['lost']} soldiers fell." if done.get("lost") else ""
                if done.get("won", True):
                    line = f"Guild quest done: {done['quest']['text']} (+{done['renown']} guild renown).{lost}"
                else:
                    line = f"Your army was beaten: {done['quest']['text']} failed.{lost}"
            elif action == "buff":
                r = gld.buy_buff(g, character["id"], target)
                line = f"{g['name']} spends renown: {gld.CITY_BUFFS[target]['label']} rank {r}."
            elif action == "charter":
                h = bld.all_(store).get(target)
                if not h:
                    raise _core.PlayError("No such village")
                gld.charter(store, g, character, h)
                line = f"{h['name']} is chartered as the city of {g['name']}."
            elif action == "tax":
                city = gld.city_of(store, g)
                if not city or city["owner"] != character["id"]:
                    raise _core.PlayError("Only the city's founder sets its taxes")
                t = gld.set_tax(city, n)
                bld._save(store, city)
                line = f"Taxes in {city['name']} set at {t}%."
            else:
                raise _core.PlayError("No such order")
            if g and action != "quest":  # a quest notes itself
                gld.note(g, line, day)
    except (gld.GuildError, mp_.ManpowerError) as e:
        raise _core.PlayError(str(e)) from e
    if g:
        gld.save(store, g)
    play["turn"] += 1
    store.add_message("guild", line, {"action": action}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return guild_view(store)


# ---- armies and war (app/play/armies.py) -------------------------------------------------


def army_view(store: WorldStore) -> dict[str, Any]:
    _manpower_on(store)
    play, character = _core._require(store)
    companions = len(_core._party(store, play))
    region = ren.region_here(store)
    g = arm.garrison(store, region["id"]) if region else None
    mine_ = arm.banner(store, character)["id"] if (g and g["ruler"] and g["ruler"]["data"].get("player_banner")) else None
    day = int(clk.read(store)["day"])
    last = (character.get("manpower") or {}).get("last_battle")
    return {
        "soldiers": arm.soldiers(character),
        "strength": arm.strength(character, companions),
        "commanders": arm.commanders(character, companions),
        "region": {
            "id": region["id"],
            "name": region["name"],
            "ruler": g["ruler"]["name"] if g["ruler"] else None,
            "garrison": g["strength"] if g["ruler"] else 0,
            "ours": bool(g["ruler"] and g["ruler"]["id"] == mine_),
        }
        if region and g
        else None,
        "ready": last is None or day - int(last) >= arm.WAR_COOLDOWN,
        "battles": list((character.get("manpower") or {}).get("battles") or [])[:10],
    }


async def army_attack(llm: LLMService, store: WorldStore) -> dict[str, Any]:
    """March on the faction that rules the region the party stands in."""
    _manpower_on(store)
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    region = ren.region_here(store)
    if not region:
        raise _core.PlayError("Stand in the region you mean to take")
    g = arm.garrison(store, region["id"])
    ruler = g["ruler"]
    if not ruler:
        raise _core.PlayError(f"No one rules {region['name']}: there's nothing to take")
    flag = ruler["data"].get("player_banner")
    if flag and flag in (character["id"], (gld.of_hero(store, character["id"]) or {}).get("id")):
        raise _core.PlayError(f"{region['name']} is already yours")
    power = arm.strength(character, len(_core._party(store, play)))
    if not arm.soldiers(character):
        raise _core.PlayError("You have no army: put some of your people on the army job")
    m = mp_.of(character)
    day = int(clk.read(store)["day"])
    if m.get("last_battle") is not None and day - int(m["last_battle"]) < arm.WAR_COOLDOWN:
        raise _core.PlayError("Your army needs a day to recover")
    result = arm.battle(random.Random(), power, int(g["strength"]))
    dead = arm.lose_soldiers(character, result["loss"])
    m["last_battle"] = day
    took = False
    if result["won"]:
        flag = arm.banner(store, character)
        took = arm.take_region(store, region["id"], flag["id"]) > 0
        if took:
            chron.region_taken(store, region["name"], flag["name"])
    rep_.apply_changes(store, [RepChange(who=ruler["name"], change=arm.ANGER, reason=f"attacked {region['name']}")], day)
    text = await arm.report(llm, store, region["name"], ruler["name"], result, dead, took)
    m["battles"] = ([{"day": day, "where": region["name"], "foe": ruler["name"], "won": result["won"], "lost": dead, "report": text}]
                    + list(m.get("battles") or []))[:20]  # fmt: skip
    play["turn"] += 1
    store.add_message("war", text, {"won": result["won"], "region_id": region["id"], "took": took}, play["turn"])
    if took:
        store.add_message("war", f"{region['name']} now answers to your banner.", {"region_id": region["id"]}, play["turn"])
    store.log_event("battle", {"region_id": region["id"], "won": result["won"], "lost": dead})
    _core._save_character(store, character)
    store.set_meta("play", play)
    return _core.view(store)


# ---- ships (app/play/ships.py) --------------------------------------------------------------


def ships_view(store: WorldStore) -> dict[str, Any]:
    play, character = _core._require(store)
    town = shop.settlement_here(store)
    here = _core._party_hex(store)
    day = int(clk.read(store)["day"])
    yard = bool(town and any(b["type"] == "shipyard" and int(b["level"]) >= 1 for b in (bld.at(store, town["id"], character["id"]) or {}).get("buildings", [])))
    return {
        "ships": ships_.view(character, day),
        "port": town["name"] if ships_.is_port(store, town) else None,
        "for_sale": ships_.for_sale(store, town),
        "shipyard": yard,
        "build": [{"type": k, "label": t["label"], "gold": round(t["price"] * ships_.BUILD_SHARE), "wood": t["price"] // 40,
                   "metal": t["price"] // 120, "days": ships_.BUILD_DAYS[k]} for k, t in ships_.TYPES.items()] if yard else [],  # fmt: skip
        "sailing": bool(play.get("fleet")),
        "can_sail": "" if play.get("fleet") else ships_.fleet_problem(store, _travel._heroes(store), here, day),
        "at_sea": bool(here and (store.get_hexes([tuple(here)]) or [{}])[0].get("terrain") in ships_.WATER),
        "crew_needed": ships_.crew_needed(character),
    }


def ship_action(store: WorldStore, action: str, ship_id: str = "", kind: str = "", name: str = "") -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    here = _core._party_hex(store)
    day = int(clk.read(store)["day"])
    try:
        if action == "buy":
            if not town:
                raise _core.PlayError("Buy ships at a port")
            s = ships_.buy(store, character, town, kind, name.strip()[:40])
            line = f"You buy {s['name']}, a {ships_.TYPES[kind]['label'].lower()}, in {town['name']}."
        elif action == "sell":
            if not town:
                raise _core.PlayError("Sell ships at a port")
            line = f"You sell a ship for {ships_.sell(store, character, town, ship_id)} gold."
        elif action == "choose":
            line = f"{ships_.choose(character, ship_id)['name']} is now the ship you sail."
        elif action == "repair":
            if not ships_.is_port(store, town):
                raise _core.PlayError("Repair ships at a port")
            line = f"Shipwrights make your ship whole for {ships_.repair(character, ship_id, here)} gold."
        elif action == "order":
            h = bld.at(store, town["id"], character["id"]) if town else None
            if not h or not any(b["type"] == "shipyard" and int(b["level"]) >= 1 for b in h["buildings"]):
                raise _core.PlayError("Order ships at your own shipyard")
            if kind not in ships_.TYPES:
                raise _core.PlayError("No such ship")
            s = ships_.order(character, kind, here, day, name.strip()[:40])
            line = f"Your shipyard lays down {s['name']}: ready on day {s['ready_day']}."
        elif action == "sail":
            if play.get("fleet"):
                raise _core.PlayError("You're already under sail")
            problem = ships_.fleet_problem(store, _travel._heroes(store), here, day)
            if problem:
                raise _core.PlayError(problem)
            play["fleet"] = {"since": day}
            line = "You go aboard and set sail: pick a destination over the water."
        elif action == "ashore":
            if not play.get("fleet"):
                raise _core.PlayError("You aren't at sea")
            cell = (store.get_hexes([tuple(here)]) or [{}])[0] if here else {}
            if cell.get("terrain") in ships_.WATER:
                raise _core.PlayError("Sail to a shore first")
            play["fleet"] = None
            line = "You go ashore; your ships ride at anchor here."
        else:
            raise _core.PlayError("No such order")
    except ships_.ShipError as e:
        raise _core.PlayError(str(e)) from e
    play["turn"] += 1
    store.add_message("travel", line, {"ship": action}, play["turn"])
    _core._save_character(store, character)
    store.set_meta("play", play)
    return ships_view(store)
