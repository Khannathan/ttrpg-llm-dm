"""Fights: starting card and naval fights, loot, the end of a fight, grind spots, bosses.

Part of the play session (see ``app.play.session``, which re-exports every name)."""

from __future__ import annotations

import random
from typing import Any
from app.llm.client import LLMError
from app.llm.structured import LLMService
from app.play import fog
from app.play import track as trk
from app.play import raids as raids_
from app.play import loot as loot_
from app.play import quests as qst
from app.play import artifacts as arts
from app.play import naval
from app.play import ships as ships_
from app.worldgen.settings import addon_on
from app.play import renown as ren
from app.play import reputation as rep_
from app.play import shop
from app.play import parties as pty
from app.play import narrate as nar
from app.play import grind as grd
from app.play import bosses
from app.play import chronicle as chron
from app.play import relics as rel
from app.play import pets as pet_
from app.play import mounts as mnt
from app.play.cards import catalog as cat
from app.play.cards import decks as cdecks
from app.play.cards import gimmicks as cgm
from app.play.cards import rewards as crw
from app.play.cards import engine as ceng
from app.play.cards import fight as cfight
from app.play.cards import statuses as cst
from app.rules import rulebook
from app.play.cards import style as cstyle
from app.play.dm import dm_aftermath, dm_round
from app.rules import items as itm
from app.rules import leveling as lvl
from app.rules.dice import Dice
from app.storage.world_store import ADVENTURE, WorldStore
from app.worldgen import statuses as wst
from app.play.hubs import core as _core
from app.play.hubs import hero as _hero
from app.play.hubs import story as _story
from app.play.hubs import travel as _travel


def _new_fight(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    specs: list[dict[str, Any]],
    dice: Dice,
) -> cfight.CardFight:
    """Deal the party in against the foes; the code sets how many foes there are."""
    return _new_card_fight(store, play, character, specs, dice)


def _new_card_fight(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    specs: list[dict[str, Any]],
    dice: Dice,
    foe_level: int | None = None,
    vesper: str | None = None,
) -> cfight.CardFight:
    """A card fight: every hero and companion brings the deck their sheet gives them.
    ``foe_level``: the foes' own level (a grind spot), not the party's."""
    rng = getattr(dice, "rng", None) or random.Random()
    fellows = _core._fellows(store, character)
    companions = _core._party(store, play)
    for sheet in (character, *fellows, *companions):
        if cstyle.fit(store, sheet) and sheet is not character:
            _core._save_character(store, sheet)
    heroes = [cdecks.fighter(_core._combat_sheet(store, character), "pc", "player")]
    heroes += [cdecks.fighter(_core._combat_sheet(store, s), f"pc{i + 2}", "player") for i, s in enumerate(fellows)]
    heroes += [cdecks.fighter(_core._combat_sheet(store, s), f"ally{i + 1}", "ai") for i, s in enumerate(companions)]
    if companions:  # companions who like the hero lend a bond card (rework stage 14)
        from app.play.cards import bonds
        from app.play.cards import engine as _eng

        lent = bonds.cards([_core._combat_sheet(store, c) for c in companions], int(character.get("level", 1)))
        heroes[0]["deck"] += _eng._unique(lent)
    helpers = []
    for n, sheet in enumerate((character, *fellows)):  # each hero's active pet comes along
        mine = pet_.active(sheet)
        if mine:
            helpers.append(pet_.fighter(mine, int(sheet.get("level", 1)), uid=f"pet{n + 1}"))
    friends = rep_.allies(store)
    if friends and rng.random() < rep_.ALLY_ODDS:
        name = f"A sworn blade of {friends[0]['faction']}"
        helpers.append(cdecks.helper(name, int(character.get("level", 1))))
    held = None  # foes kept inside the continent's levels (app/play/tiers.py)
    if foe_level is None:
        from app.play import tiers

        mine = [int(h.get("level", 1)) for h in heroes]
        held = tiers.travel_level(store, round(sum(mine) / len(mine)), _core._party_hex(store))
        foe_level = held
    if vesper and vesper != "hunt":
        from app.play.vesperfall import blessing

        district = play["vesper"]
        for h in heroes:
            if h["controlled"] == "player":
                h["deck"].extend(blessing(k, h["level"]) for k in district["run"]["cards"])
                if district.get("clue"):
                    h["ward"] += 3
    battle = ceng.start_battle(
        rng,
        heroes,
        specs,
        difficulty=play.get("difficulty", "normal"),
        helpers=helpers,
        foe_level=foe_level,
        foe_hp=grd.reference_hp(foe_level) if foe_level else None,
        status_defs=wst.of(store),
    )
    if vesper:
        battle["vesper"] = vesper
    if held:
        battle["continent_level"] = held
    return cfight.CardFight(battle)


def _new_naval_fight(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], event: dict[str, Any], dice: Dice
) -> cfight.CardFight:
    """Ship against ship (app/play/naval.py): each player's ship fights; companions are aboard."""
    rng = getattr(dice, "rng", None) or random.Random()
    sheets = [character, *[f for f in _core._fellows(store, character) if ships_.active(f)]]
    heroes = [naval.fighter(s, "pc" if i == 0 else f"pc{i + 1}") for i, s in enumerate(sheets)]
    level = max(1, round(sum(int(s.get("level", 1)) for s in sheets) / len(sheets)))
    battle = ceng.start_battle(
        rng, heroes, naval.foe_specs(event), difficulty=play.get("difficulty", "normal"),
        foe_level=level, foe_hp=grd.reference_hp(level), status_defs=wst.of(store),
    )  # fmt: skip
    battle["naval"] = {"kind": event["kind"], "by": event.get("by"),
                       "ships": {s["name"]: s.get("ship") for s in event["specs"]}}  # fmt: skip
    return cfight.CardFight(battle)


async def _end_naval(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], fight: cfight.CardFight, dice: Dice | None
) -> None:
    """Settle a fight at sea: hulls from the fight, then spoils or losses."""
    fellows = _core._fellows(store, character)
    sheets = [character, *fellows]
    naval.sync_hulls(fight.battle, sheets)
    kind = fight.battle["naval"]["kind"]
    if fight.status == "victory":
        xp = fight.xp_total
        dice = dice or Dice()
        gold = sum(dice.roll(LOOT_GOLD[c.threat]).total for c in fight.combatants if c.side == "enemy" and c.threat)
        for h in sheets:
            h["xp"] = int(h.get("xp", 0)) + rel.boosted(h, "xp", xp)
        for ally in _core._party(store, play):
            ally["xp"] = int(ally.get("xp", 0)) + xp
            _hero._companion_levels(store, play, ally)
            _core._save_character(store, ally)
        character["gold"] = int(character.get("gold", 0)) + gold
        text = (f"The sea is yours. Everyone gains {xp} XP" + (f", and you haul in {gold} gold of wreckage." if gold else ".")
                if kind != "beast" else f"The thing sinks back into the deep. Everyone gains {xp} XP.")  # fmt: skip
    elif fight.status == "defeat":
        lost = 0
        for h in sheets:
            cut = int(h.get("gold", 0)) // 4
            lost += cut
            h["gold"] = int(h.get("gold", 0)) - cut
            ship = ships_.active(h)
            if ship:
                ship["hull"] = 1
        text = (f"Your fleet strikes its colours. They take {lost} gold and leave your ships drifting, barely afloat."
                if kind != "beast" else "Battered half to splinters, your ships limp away from the thing in the water.")  # fmt: skip
    else:
        text = "You crowd on sail and leave them in your wake."
    for f in fellows:
        _core._save_character(store, f)
    play["mode"] = "explore"
    play["combat"] = None
    play["turn"] += 1
    store.add_message("combat", text, {"event": "end", "status": fight.status, "naval": True}, play["turn"])
    store.log_event("combat_ended", {"status": fight.status, "naval": True})
    _core._save_character(store, character)
    store.set_meta("play", play)
    play["suggestions"] = _story.suggest(store, character, [])


async def naval_board(llm: LLMService, dice: Dice, store: WorldStore, target_id: str) -> dict[str, Any]:
    """Board a battered enemy ship: the fight at sea ends and the party fights its crew."""
    play, character = _core._require(store)
    if play["mode"] != "combat" or not cfight.is_cards(play.get("combat")):
        raise _core.PlayError("You aren't in a fight")
    fight = cfight.CardFight.from_dict(play["combat"])
    nav = fight.battle.get("naval")
    if not nav:
        raise _core.PlayError("There's nothing to board")
    target = next((f for f in naval.boardable(fight.battle) if f["id"] == target_id), None)
    if not target:
        raise _core.PlayError("Batter it down to half its hull first (monsters can't be boarded)")
    fellows = _core._fellows(store, character)
    naval.sync_hulls(fight.battle, [character, *fellows])
    for f in fellows:
        _core._save_character(store, f)
    play["combat"] = None
    play["mode"] = "explore"
    store.add_message("combat", f"Grapples fly: you board {target['name']}!", {"board": target["name"]}, play["turn"])
    board = _new_fight(store, play, character, naval.crew_specs(target, nav["kind"]), dice)
    base = next((v for k, v in (nav.get("ships") or {}).items() if k and target["name"].startswith(k)), None)
    board.battle["boarding"] = {"name": target["name"], "kind": nav["kind"], "ship": base}
    _open_fight(store, play, character, board)
    if board.status != "active":
        await _end_combat(llm, store, play, character, board, dice)
    return await _finish(llm, store, play, character)


def _guards(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], dice: Dice
) -> cfight.CardFight | None:
    """In a town that loathes the player, the watch comes for them (once a day)."""
    town = shop.settlement_here(store)
    day = int((store.get_meta("clock") or {}).get("day", 1))
    if (
        not town
        or play.get("mode") == "combat"
        or play.get("guards_day") == day
        or rep_.town_standing(store, town) > rep_.GUARDS_AT
    ):
        return None
    play["guards_day"] = day
    store.add_message(
        "reputation",
        f"The watch of {town['name']} recognises you. They draw steel.",
        {"change": -1, "guards": True},
        play["turn"],
    )
    specs = [
        {"name": "Town guard", "threat": "standard", "count": 3, "attack_name": "a halberd",
         "ranged": False, "description": f"The watch of {town['name']}."},
        {"name": "Guard crossbowman", "threat": "standard", "count": 1, "attack_name": "a crossbow",
         "ranged": True, "description": f"The watch of {town['name']}."},
    ]  # fmt: skip
    fight = _new_fight(store, play, character, specs, dice)
    _open_fight(store, play, character, fight)
    return fight


def _foe_roster(fight: cfight.CardFight) -> str:
    """'3 Ash wolves (snapping jaws)', as the DM must describe them."""
    counts: dict[str, list[Any]] = {}
    for c in fight.combatants:
        if c.side == "enemy":
            counts.setdefault(c.name, []).append(c)
    parts = []
    for name, group in counts.items():
        parts.append(
            f"{len(group)} x {name} ({group[0].attack_name}, {group[0].threat})"
        )
    return "; ".join(parts)


def _open_fight(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: cfight.CardFight,
) -> None:
    play["mode"] = "combat"
    play["suggestions"] = []
    _travel._stop_training(store, "A fight breaks out!", character)
    names = ", ".join(c.name for c in fight.combatants if c.side == "enemy")
    store.add_message(
        "combat", f"Combat! You face {names}.", {"event": "start"}, play["turn"]
    )
    _log_combat(store, play, fight, 0)
    _sync_hp(store, character, fight)
    play["combat"] = fight.to_dict()


FIND_PRICE_LIMIT = 75  # a found item worth more than this is the DM getting generous


def _take_items(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    found: list[Any],
    source: str,
    rarities: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Add items the DM described, with stats from the item rules. Returns what was added."""
    added = []
    for i, f in enumerate(found[:2]):
        kind = getattr(f, "base", None)
        base = kind.value if kind is not None else itm.guess_base(f.name, f.description)
        rarity = (rarities or [])[i] if rarities and i < len(rarities) else "common"
        if source == "found" and itm.BASES[base]["price"] > FIND_PRICE_LIMIT:
            continue
        item = itm.add_item(
            character, itm.make_item(base, f.name, rarity, f.description, source=source, level=int(character.get("level", 1)))
        )
        added.append(item)
    if added:
        names = ", ".join(
            a["name"] + (f" ({a['rarity']})" if a["rarity"] != "common" else "")
            for a in added
        )
        store.add_message(
            "loot",
            f"You take: {names}.",
            {"items": [a["id"] for a in added]},
            play["turn"],
        )
    return added


LOOT_GOLD = {"minion": "1d6", "standard": "2d6", "elite": "4d6+10", "boss": "10d10+20"}


def _renown_buff(store: WorldStore, character: dict[str, Any], buff: str) -> float:
    """A renown favour the hero holds in the region the party stands in (``play.renown``)."""
    region = ren.region_here(store)
    return ren.factor(character, region["id"] if region else None, buff)


def _cape_slot(item: dict[str, Any]) -> dict[str, Any]:
    """Artifacts of Power: about one epic-or-better cape in a thousand lets its wearer
    carry a second artifact."""
    if item.get("kind") == "cape" and cat.rarity_rank(item) >= 3 and random.random() < 1 / arts.CAPE_SLOT_ODDS:
        item["artifact_slot"] = True
        item["description"] = (item.get("description") or "") + " Its clasp could bear a second artifact."
    return item


def _artifact_spoils(store: WorldStore, play: dict[str, Any], character: dict[str, Any], fight: Any) -> None:
    """Artifacts of Power: worn artifacts grow, a boss leaves essence, and a world boss
    may give up its artifact (app/play/artifacts.py)."""
    rng = random.Random()
    for h in (character, *_core._fellows(store, character)):
        lines = arts.gain(h, int(fight.xp_total))
        for line in lines:
            store.add_message("loot", line, {"artifact": True}, play["turn"])
        if lines and h is not character:
            _core._save_character(store, h)
    lair = _boss_of(fight)
    if not lair:
        return
    itm.add_item(character, arts.essence(lair, rng.randint(2, 4) if lair["world"] else rng.randint(1, 2)))
    if lair["world"]:
        found = arts.on_kill(store, lair, rng)
        if found:
            itm.add_item(character, found)
            chron.artifact_claimed(store, character, found, lair["name"])
            store.add_message(
                "loot",
                f"{lair['name']} gives up its artifact: {found['name']}! Only one exists in the world.",
                {"artifact": found["id"], "hero": character["id"]},
                play["turn"],
            )


def ordinary_loot(
    dice: Dice, fight: Any, level: int = 1, hero_id: str = "", chance: float = 1.0
) -> list[dict[str, Any]]:
    """What one hero finds on the fallen (personal loot, see ``play.loot``): gear and scrolls
    by the drop tables, plus pocket finds. Items, ready to add. A grind spot's fight drops
    gear of the spot's level, and its region's hardest spot now and then a unique."""
    rng = getattr(dice, "rng", None) or random.Random()
    foes = loot_.fallen(fight)
    spot = _grind_of(fight)
    held = (getattr(fight, "battle", None) or {}).get("continent_level") if isinstance(getattr(fight, "battle", None), dict) else None
    if held:
        level = int(held)  # drops of the land's levels, not the party's
    if spot:
        level = int(spot["level"])
    if _boss_of(fight):
        level = int(_boss_of(fight)["level"])
    found = loot_.roll_drops(rng, foes, level, hero_id, chance=chance) + loot_.pouch_finds(rng, foes)
    if spot and spot.get("hardest") and rng.random() < grd.UNIQUE_CHANCE:
        found.append(loot_.bind(loot_.unique_drop(rng, level), hero_id))
    boss = _boss_of(fight)
    if boss and getattr(fight, "status", "") == "victory":
        floor = bosses.WORLD_FLOOR if boss["world"] else bosses.REGION_FLOOR
        unique = bosses.WORLD_UNIQUE if boss["world"] else 0.0
        found.insert(0, loot_.trophy(rng, int(boss["level"]), hero_id, floor, boss, unique))
    return found


def _boss_of(fight: Any) -> dict[str, Any] | None:
    """The great foe a card fight is against (a lair), as the fight recorded it, or None."""
    battle = getattr(fight, "battle", None)
    return (battle or {}).get("world_boss") if isinstance(battle, dict) else None


def _grind_of(fight: Any) -> dict[str, Any] | None:
    """The grind spot a card fight is at, as the fight recorded it, or None."""
    battle = getattr(fight, "battle", None)
    return (battle or {}).get("grind") if isinstance(battle, dict) else None


def _take_loot(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: Any,
    dice: Dice,
) -> list[dict[str, Any]]:
    """Each hero's own drops go straight into their pack."""
    arts_on = addon_on(store, "artifacts_of_power")
    taken = [
        itm.add_item(character, _cape_slot(item) if arts_on else item)
        for item in ordinary_loot(
            dice, fight, int(character.get("level", 1)), character["id"], chance=1 + _renown_buff(store, character, "spoils")
        )
    ]
    if taken:
        names = ", ".join(
            i["name"] + (f" ({i['rarity']})" if i.get("rarity", "common") != "common" else "") for i in taken
        )
        store.add_message(
            "loot",
            f"{character['name']} takes {names}.",
            {"items": [i["id"] for i in taken], "hero": character["id"]},
            play["turn"],
        )
    rng = getattr(dice, "rng", None) or random.Random()
    _pet_after_fight(store, play, character, fight, rng)
    horn = mnt.roll_horn(rng, _grind_of(fight))
    if horn:
        itm.add_item(character, horn)
        store.add_message("loot", f"{character['name']} finds {horn['name']}!", {"hero": character["id"], "horn": True}, play["turn"])
    finds = rel.roll_finds(rng, character, loot_.fallen(fight), _grind_of(fight), bool(_boss_of(fight)))
    if finds:
        store.add_message(
            "loot",
            f"{character['name']} finds " + "; ".join(rel.describe(store, finds, character)) + ".",
            {"relics": finds, "hero": character["id"]},
            play["turn"],
        )
    return taken


def _pet_after_fight(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], fight: Any, rng: random.Random
) -> None:
    """After a won fight: the active pet's share of the XP, what it fetched, and now and then
    a young creature left behind among the fallen."""
    lines = []
    mine = pet_.active(character)
    if mine:
        if pet_.gain(mine, round(int(getattr(fight, "xp_total", 0)) * pet_.XP_SHARE)):
            lines.append(f"{mine['name']} grows stronger (pet level {mine['level']}).")
        found = pet_.find(rng, mine, int(character.get("level", 1)))
        if found:
            itm.add_item(character, found)
            lines.append(f"{mine['name']} brings back {found['name']}.")
    young = pet_.roll_drop(rng, loot_.fallen(fight), pet_.animals_here(store, _core._party_hex(store)))
    if young:
        try:
            pet_.adopt(character, young)
            lines.append(f"A young {young['species']} follows {character['name']} from the fight: a new pet.")
        except ValueError:
            pass
    if lines:
        store.add_message("loot", " ".join(lines), {"pet": True, "hero": character["id"]}, play["turn"])


LOOT_WINDOW_S = 60  # how long the party has to say need or pass


def claim_loot(store: WorldStore, hero_id: str, loot_id: str, choice: str) -> None:
    play = _core.get_play(store) or {}
    entry = next((e for e in play.get("loot", []) if e["id"] == loot_id), None)
    if not entry:
        raise _core.PlayError("That's already been shared out")
    if hero_id not in pty.players(store, ADVENTURE.get()):
        raise _core.PlayError("Only the party can claim it")
    entry["claims"][hero_id] = "need" if choice == "need" else "pass"
    store.set_meta("play", play)


def settle_loot(store: WorldStore, present: set[str], dice: Dice | None = None, now: float | None = None) -> bool:
    """Hand out spoils everyone here has answered for (or whose time is up). Needers roll a
    d100 and the highest takes it; if nobody needs it, the party leader carries it to sell.
    ``present``: the heroes whose players are here. Returns True if anything was settled."""
    import time as _time

    play = _core.get_play(store) or {}
    if not play.get("loot"):
        return False
    now = now or _time.time()
    dice = dice or Dice()
    heroes = pty.players(store, ADVENTURE.get())
    waiting = [h for h in heroes if h in present] or heroes
    kept, done = [], False
    for entry in play["loot"]:
        if now < entry["deadline"] and any(h not in entry["claims"] for h in waiting):
            kept.append(entry)
            continue
        needers = [h for h in heroes if entry["claims"].get(h) == "need"]
        rolls = {h: dice.roll("1d100").total for h in needers}
        winner = max(needers, key=lambda h: rolls[h]) if needers else heroes[0]
        sheet = store.get_character(winner)
        if sheet:
            itm.add_item(sheet, entry["item"])
            _core._save_character(store, sheet)
            names = {h: (store.get_character(h) or {}).get("name", "?") for h in needers}
            how = (
                " (" + ", ".join(f"{names[h]} rolled {rolls[h]}" for h in needers) + ")"
                if len(needers) > 1
                else " (the only one who needed it)" if needers else " (nobody needed it)"
            )
            store.add_message("loot", f"{sheet['name']} takes {entry['item']['name']}{how}.", {"items": [entry["item"]["id"]], "hero": winner}, play["turn"])
        done = True
    play["loot"] = kept
    if done:
        store.set_meta("play", play)
    return done


def _log_combat(
    store: WorldStore, play: dict[str, Any], fight: cfight.CardFight, start_at: int
) -> None:
    for entry in fight.log[start_at:]:
        text = cfight.describe(entry)
        if text:
            store.add_message("combat", text, {**entry, "cards": True}, play["turn"])


def _sync_hp(store: WorldStore, character: dict[str, Any], fight: cfight.CardFight) -> None:
    """Copy hit points, resources and belt items used from the fight back to every sheet
    (``character`` is updated in place and saved by the caller; the others are saved here)."""
    _sync_cards(store, character, fight)


def _sync_cards(store: WorldStore, character: dict[str, Any], fight: cfight.CardFight) -> None:
    """HP (back to the sheet's own scale), limited uses spent, and belt items used."""
    for f in fight.battle["fighters"]:
        if f["side"] != "party" or not f.get("character_id") or f.get("ship"):
            continue  # (a ship's hull is settled by naval.sync_hulls)
        mine = f["character_id"] == character["id"]
        sheet = character if mine else store.get_character(f["character_id"])
        if not sheet:
            continue
        sheet["hp"] = max(0, round(f["hp"] / cdecks.card_factor(sheet)))
        stays = cst.lingering(f.get("statuses") or {}, fight.battle.get("status_defs"))
        if stays:
            sheet.setdefault("lingering", {}).update(stays)
        if f.get("resources"):
            sheet["resources"] = f["resources"]
        for item_id in f.pop("belt_used", []) or []:
            if any(i["id"] == item_id for i in sheet.get("inventory", [])):
                itm.remove_item(sheet, item_id, 1)
        if fight.battle["status"] != "active" and not f.get("grown"):
            f["grown"] = True  # a gimmick's Bond or forge grows once a fight
            g = cgm.of_fighter(f)
            lines = g.after_fight(sheet, f, fight.battle) if g else []
            if lines:
                play = _core.get_play(store)
                store.add_message("combat", f"{sheet['name']}: " + " ".join(lines), {"gimmick": g.id}, (play or {}).get("turn", 0))
        if not mine:
            _core._save_character(store, sheet)


async def _end_combat(
    llm: LLMService,
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: cfight.CardFight,
    dice: Dice | None = None,
) -> None:
    """Settle the fight's results in code, then let the DM narrate the aftermath."""
    if fight.battle.get("vesper"):
        if fight.status != "defeat" or not play.get("permadeath"):
            from app.play.vesperfall import resolve

            resolve(store, play, character, fight, dice or Dice())
            return
        play["vesper"].pop("run", None)
    if (getattr(fight, "battle", None) or {}).get("naval"):
        await _end_naval(store, play, character, fight, dice)
        return
    foes = ", ".join(c.name for c in fight.combatants if c.side == "enemy")
    if fight.status == "victory":
        xp = fight.xp_total
        valor = round(xp * _renown_buff(store, character, "valor"))
        character["xp"] = int(character.get("xp", 0)) + rel.boosted(character, "xp", xp + valor)
        character["hp"] = max(1, character["hp"])  # carried through by a companion
        for ally in _core._party(store, play):
            ally["xp"] = int(ally.get("xp", 0)) + xp
            ally["hp"] = max(1, ally["hp"])
            _hero._companion_levels(store, play, ally)
            _core._save_character(store, ally)
        big = [c for c in fight.combatants if c.side == "enemy" and c.threat in ("elite", "boss")]
        if big:
            from app.play.hubs import companions as _cmp

            _cmp.deed(store, play, "boss", f"{big[0].name} is felled")
            _cmp.chatter(store, play, "boss", foe=big[0].name, hero=character["name"].split()[0])
        else:
            from app.play.hubs import companions as _cmp

            hurt = character["hp"] * 10 < character["max_hp"] * 3
            _cmp.chatter(store, play, "hurt" if hurt else "win", hero=character["name"].split()[0])
        for fellow in _core._fellows(store, character):  # every hero in the party earns it
            fellow["xp"] = int(fellow.get("xp", 0)) + rel.boosted(fellow, "xp", xp)
            fellow["hp"] = max(1, fellow["hp"])
            _core._save_character(store, fellow)
        dice = dice or Dice()
        gold = round(sum(
            dice.roll(LOOT_GOLD[c.threat]).total
            for c in fight.combatants
            if c.side == "enemy" and c.threat
        ) * rulebook.num("economy.gold"))
        heroes = [character, *_core._fellows(store, character)]
        if len(heroes) > 1:
            # A party splits the purse evenly and decides the spoils by need or pass.
            share, extra = divmod(gold, len(heroes))
            for n, h in enumerate(heroes):
                h["gold"] = int(h.get("gold", 0)) + rel.boosted(h, "gold", share + (extra if n == 0 else 0))
                if n:
                    _core._save_character(store, h)
            # Personal loot: each hero finds their own drops.
            taken = []
            for h in heroes:
                got = _take_loot(store, play, h, fight, dice)
                if h is not character and got:
                    _core._save_character(store, h)
                taken += got
            found = f"{gold} gold ({share} each)" + "".join(f", {i['name']}" for i in taken)
            result = f"Victory. Everyone gains {xp} XP. You find {found}."
        else:
            character["gold"] = int(character.get("gold", 0)) + rel.boosted(character, "gold", gold)
            taken = _take_loot(store, play, character, fight, dice)
            found = f"{gold} gold" + "".join(f", {i['name']}" for i in taken)
            result = f"Victory. You gain {xp} XP and find {found}."
        gone = [c for c in fight.combatants if c.side == "enemy" and c.out]
        yielded = [c.name for c in gone if c.out == "surrendered"]
        play["captives"] = {"names": yielded, "turn": play["turn"]} if yielded else None
        ran = [c.name for c in gone if c.out == "fled"]
        ready = lvl.status(character)
        if ready["pending"]:
            result += f" You have enough experience to reach level {ready['level'] + 1}: level up when you're ready."
        task = (
            f"The player won the fight against {foes}. They have {character['hp']}/{character['max_hp']} HP left "
            f"and took {found} from the fallen (already settled by the game). In one short paragraph, describe "
            "the scene after the fight and one telling detail: a clue, a consequence, or something about who these "
            "foes were."
            + (
                f" {', '.join(yielded)} surrendered and kneel before the player, waiting to see what happens to them; "
                "end there so the player can decide (question them, let them go, or worse)."
                if yielded
                else ""
            )
            + (f" {', '.join(ran)} fled and may spread word or return." if ran else "")
        )
    elif fight.status == "defeat" and play.get("permadeath"):
        character["hp"] = 0
        character["dead"] = True
        play["over"] = True
        chron.fallen(store, character, foes)
        result = f"Defeat. {character['name']} falls, and does not rise again."
        task = (
            f"The player character {character['name']} was killed by {foes}. This is the end of their story. "
            "Write a short, dignified epilogue: how they fell, and what the world remembers of them."
        )
    elif fight.status == "defeat":
        lost = int(character.get("gold", 0)) // 2
        character["gold"] = int(character.get("gold", 0)) - lost
        character["hp"] = 1
        for ally in _core._party(store, play):
            ally["hp"] = 1
            _core._save_character(store, ally)
        for fellow in _core._fellows(store, character):  # each player loses half their own purse
            fellow["gold"] = int(fellow.get("gold", 0)) - int(fellow.get("gold", 0)) // 2
            fellow["hp"] = 1
            _core._save_character(store, fellow)
        result = f"Defeat. You are left for dead with 1 HP{f' and robbed of {lost} gold' if lost else ''}."
        task = (
            f"The player was beaten by {foes} and left for dead, robbed of {lost} gold. Narrate them coming to "
            "later, hurt but alive, and what they find around them."
        )
    else:
        for ally in (*_core._party(store, play), *_core._fellows(store, character)):
            ally["hp"] = max(1, ally["hp"])
            _core._save_character(store, ally)
        result = "You escape."
        task = f"The player fled from the fight with {foes} and got away. Narrate the escape and where they end up nearby."
    store.add_message(
        "combat", result, {"event": "end", "status": fight.status}, play["turn"]
    )
    spot = _grind_of(fight)
    if spot:
        _grind_result(store, play, spot, fight.status)
    mythic = (getattr(fight, "battle", None) or {}).get("mythic_mount")
    if mythic and fight.status == "victory":
        beast = mnt.make("unique", random.Random(), name=mythic["name"], mythic=True, description=mythic["description"])
        line = mnt.take_in(store, character, beast, _core._party_hex(store))
        won = dict(store.get_world_meta("mythic_won") or {})
        won.setdefault(mythic["id"], []).append(character["id"])
        store.set_world_meta("mythic_won", won)
        store.add_message("loot", f"{mythic['name']} bows its head to {character['name']}. {line}", {"mythic": mythic["id"]}, play["turn"])
    boarded = (getattr(fight, "battle", None) or {}).get("boarding")
    if boarded and fight.status == "victory":
        prize = naval.PRIZE_GOLD * int(character.get("level", 1))
        character["gold"] = int(character.get("gold", 0)) + prize
        line = f"{boarded['name']} is yours to strip: {prize} gold in her hold."
        if boarded.get("ship") in ships_.TYPES and random.random() < naval.CAPTURE_ODDS:
            prize_ship = ships_.make(boarded["ship"], f"The captured {boarded['name']}", _core._party_hex(store))
            prize_ship["hull"] = max(1, prize_ship["max_hull"] // 3)
            ships_.owned(character).append(prize_ship)
            line += f" And she still floats: you take her as a prize ({ships_.TYPES[boarded['ship']]['label']})."
        store.add_message("loot", line, {"boarding": boarded["name"]}, play["turn"])
    guarded = (getattr(fight, "battle", None) or {}).get("relic_guardian")
    if guarded and fight.status == "victory":
        ren.award(store, character, ren.GUARDIAN, "freed a relic from its guardian", play["turn"])
        q = next((q for q in qst.active(store) if q.get("relic") == guarded), None)
        if q:
            qst.finish(store, q["id"], character, _core._party(store, play), play["turn"])
    if fight.status == "victory" and addon_on(store, "artifacts_of_power"):
        _artifact_spoils(store, play, character, fight)
    raid = (getattr(fight, "battle", None) or {}).get("raid")
    if raid and fight.status == "victory":
        town = store.get_entity(raid["town_id"])
        line = raids_.repelled(store, town, character, play["turn"]) if town else ""
        if line:
            store.add_message("loot", line, {"raid": raid["town_id"], "repelled": True}, play["turn"])
    delving = (getattr(fight, "battle", None) or {}).get("delve")
    if delving:
        from app.play.hubs import delve as _delve

        _delve.after_fight(store, play, character, fight.status)
    lair = _boss_of(fight)
    if lair and fight.status == "victory":
        bosses.slain(store, lair["id"])
        chron.boss_slain(store, lair, world_boss=bool(lair["world"]))
        ren.award(store, character, ren.WORLD_BOSS if lair["world"] else ren.LAIR, f"felled {lair['name']}", play["turn"])
        crw.offer(character, "world_boss" if lair["world"] else "region_boss")
        store.add_message("loot", f"Three cards are yours to choose from for felling {lair['name']}: see your deck screen.",
                          {"reward": "cards"}, play["turn"])  # fmt: skip
        back = (bosses.WORLD_RESPAWN if lair["world"] else bosses.REGION_RESPAWN) // 3600
        store.add_message(
            "combat",
            f"{lair['name']} falls. Its lair stands empty, for now: in about {back} hours something new will claim it.",
            {"boss": lair["id"], "slain": True},
            play["turn"],
        )
    # Decided before the quest log moves on, so a fight that finished a quest gets the DM.
    # A grind spot's fights never call the DM; nor do a lair's.
    stock = bool(spot) or bool(delving) or bool(lair) or bool(raid) or bool(guarded) or bool(mythic) or bool(boarded) or not nar.aftermath_needs_dm(
        fight, bool(play.get("permadeath")), qst.active(store), _core._party_hex(store)
    )
    if fight.status == "victory":
        _story._track_quests(store, play, character, "victory", hex_=_core._party_hex(store))
    play["mode"] = "explore"
    play["combat"] = None
    _core._save_character(store, character)
    store.set_meta("play", play)
    store.log_event(
        "combat_ended",
        {
            "status": fight.status,
            "xp": fight.xp_total if fight.status == "victory" else 0,
        },
    )
    play["suggestions"] = []
    # The results above stand on their own; the DM only adds colour, and only when the fight
    # mattered. An ordinary scrap ends with a stock line and no model call.
    if stock:
        store.add_message("dm", nar.aftermath_line(random.Random(), fight), {"stock": True}, play["turn"])
        play["suggestions"] = _story.suggest(store, character, [])
        return
    try:
        outcome = await dm_aftermath(
            llm, store, character, _core._party_hex(store), task, _core._party(store, play)
        )
    except LLMError:
        _core.log.warning("The DM couldn't narrate the aftermath", exc_info=True)
        return
    store.add_message("dm", outcome.narration, {}, play["turn"])
    _core.discover(store, [], outcome.narration, play["turn"])
    _story._react(store, play, getattr(outcome, "companions", None))
    _story._reputation(store, play, outcome.reputation, character)
    _story._quest_progress(store, play, character, outcome.quest_updates)


async def _finish(
    llm: LLMService, store: WorldStore, play: dict[str, Any], character: dict[str, Any]
) -> dict[str, Any]:
    _core._save_character(store, character)
    store.set_meta("play", play)
    _story.journal_later(llm, store)
    return _core.view(store)


async def combat_auto(llm: LLMService, dice: Dice, store: WorldStore, away: set[str] | None = None) -> dict[str, Any] | None:
    """Let the game play heroes whose players are away (``away``: their hero ids, played
    until they come back), or end the round for heroes who ran out of time (``away``
    None). Returns the new view, or None if there was nothing to do."""
    play = _core.get_play(store)
    if not play or play.get("mode") != "combat" or not play.get("combat"):
        return None
    return await _cards_auto(llm, dice, store, play, away)


CARD_MOVES = ("play", "end", "flee", "surrender", "belt")


async def card_action(
    llm: LLMService,
    dice: Dice,
    store: WorldStore,
    move: str,
    uid: str | None = None,
    target_id: str | None = None,
    index: int | None = None,
) -> dict[str, Any]:
    """One move in a card fight: play a card, end the turn, run, demand surrender, or use
    something from the belt."""
    play, character = _core._require(store)
    if play["mode"] != "combat" or not cfight.is_cards(play.get("combat")):
        raise _core.PlayError("You aren't in a card fight")
    fight = cfight.CardFight.from_dict(play["combat"])
    battle = fight.battle
    me = fight.hero_of(character["id"])
    if not me or not ceng.alive(me):
        raise _core.PlayError("Your hero can't act in this fight")
    me["auto"] = False  # they're here: they play their own hand again
    rng = getattr(dice, "rng", None) or random.Random()
    before, round_before = len(battle["log"]), battle["round"]
    skills = character.get("skills") or {}
    try:
        if move == "play":
            ceng.play_card(battle, rng, me["id"], uid or "", target_id)
        elif move == "end":
            ceng.end_turn(battle, rng, me["id"])
        elif move == "flee":
            ceng.flee(battle, rng, me["id"], max(skills.get("Athletics", 0), skills.get("Acrobatics", 0)))
        elif move == "surrender":
            ceng.demand_surrender(battle, rng, me["id"], max(skills.get("Persuasion", 0), skills.get("Intimidation", 0)))
        elif move == "belt":
            ceng.use_belt(battle, me["id"], int(index or 0), target_id)
        else:
            raise _core.PlayError("That isn't a move in a card fight")
    except ceng.CardError as exc:
        raise _core.PlayError(str(exc)) from exc
    return await _after_cards(llm, dice, store, play, character, fight, before, round_before)


async def _after_cards(
    llm: LLMService,
    dice: Dice,
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: cfight.CardFight,
    before: int,
    round_before: int,
) -> dict[str, Any]:
    play["turn"] += 1
    _log_combat(store, play, fight, before)
    _sync_hp(store, character, fight)
    play["combat"] = fight.to_dict()
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    elif not fight.battle.get("vesper"):
        await _round_line(llm, store, play, character, fight, round_before)
    return await _finish(llm, store, play, character)


async def _cards_auto(
    llm: LLMService, dice: Dice, store: WorldStore, play: dict[str, Any], away: set[str] | None
) -> dict[str, Any] | None:
    """Heroes whose players are away are played by the game; once everyone still here is
    ready, the foes act. With ``away`` None the round timer ran out: the game finishes the
    turns of everyone still choosing."""
    fight = cfight.CardFight.from_dict(play["combat"])
    battle = fight.battle
    if battle["status"] != "active":
        return None
    rng = getattr(dice, "rng", None) or random.Random()
    if away is None:  # the round timer ran out
        before, round_before = len(battle["log"]), battle["round"]
        if not ceng.time_out(battle, rng):
            return None
        character = store.get_character(play["character_id"])
        if not character:
            return None
        return await _after_cards(llm, dice, store, play, character, fight, before, round_before)
    changed = False
    for h in ceng.player_heroes(battle):
        want = h.get("character_id") in away
        changed |= bool(h.get("auto")) != want
        h["auto"] = want
    before, round_before = len(battle["log"]), battle["round"]
    here = [h for h in ceng.player_heroes(battle) if not h.get("auto")]
    if changed and here and all(h["ready"] for h in here):
        ceng.finish_hero_phase(battle, rng)
    ceng.advance(battle, rng)
    if not changed and len(battle["log"]) == before:
        return None
    character = store.get_character(play["character_id"])
    if not character:
        return None
    return await _after_cards(llm, dice, store, play, character, fight, before, round_before)


async def _round_line(
    llm: LLMService,
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    fight: cfight.CardFight,
    round_before: int,
) -> None:
    """With several players in a fight, the DM sums up each round in a sentence or two."""
    players = [c for c in fight.combatants if c.side == "party" and c.controlled == "player"]
    if fight.round <= round_before or len(players) < 2:
        return
    lines = [m["text"] for m in store.list_messages(limit=40) if m["kind"] == "combat"][-12:]
    task = (
        f"Round {round_before} of the fight just ended. What happened, as settled by the game:\n"
        + "\n".join(lines)
        + "\nIn one or two vivid sentences, describe the round as a whole. No numbers, and don't decide anything new."
    )
    try:
        line = await dm_round(llm, store, character, _core._party_hex(store), task)
    except LLMError:
        _core.log.warning("The DM couldn't sum up the round", exc_info=True)
        return
    store.add_message("dm", line.narration, {"round": round_before}, play["turn"])


def combat_order(store: WorldStore, ally_id: str, order: str, focus_id: str | None) -> dict[str, Any]:
    """Tell a companion how to fight: their own judgment, focus a foe, or hold back."""
    play, _ = _core._require(store)
    if play["mode"] != "combat" or not play.get("combat"):
        raise _core.PlayError("You aren't in a fight")
    try:
        ally = ceng.set_order(play["combat"], ally_id, order, focus_id)
    except ceng.CardError as exc:
        raise _core.PlayError(str(exc)) from exc
    store.set_meta("play", play)
    store.log_event("order", {"ally": ally["id"], "order": order, "focus": focus_id})
    return _core.view(store)


# ---- grind spots ---------------------------------------------------------------------
# Chained card fights at a spot (play.grind): no DM call anywhere. The streak counts fights
# won in a row at this spot; every fifth is the spot's boss, and beating it charges the well.


def _grind_state(play: dict[str, Any], spot_id: str, name: str = "") -> dict[str, Any]:
    """The run at this spot (a new one if the party was elsewhere): the story bar reads it."""
    g = play.get("grind") or {}
    if g.get("spot") != spot_id:
        g = {"spot": spot_id, "name": name, "streak": 0, "well": False, "won": 0}
    play["grind"] = g
    return g


def _grind_result(store: WorldStore, play: dict[str, Any], spot: dict[str, Any], status: str) -> None:
    g = _grind_state(play, spot["id"], spot.get("name", ""))
    if status == "victory":
        g["streak"] += 1
        g["won"] += 1
        if spot.get("boss_fight"):
            g["well"] = True
            store.add_message(
                "rest",
                f"With {spot['boss_name']} beaten, the well at {spot['name']} fills. Drink when you're ready.",
                {"grind": spot["id"], "well": True},
                play["turn"],
            )
    else:
        g["streak"] = 0  # the run is broken


def grind_view(store: WorldStore) -> dict[str, Any]:
    """The spot where the party stands (if any), its run so far, and the spots the party has
    seen, nearest first."""
    play, character = _core._require(store)
    here = _core._party_hex(store)
    spot = grd.spot_at(store, here)
    g = play.get("grind") or {}
    party = [character, *_core._fellows(store, character), *_core._party(store, play)]
    seen = grd.visible(store, fog.seen(store))
    if here:
        seen.sort(key=lambda s: abs(s["hex"][0] - here[0]) + abs(s["hex"][1] - here[1]))
    run = None
    if spot:
        streak = int(g.get("streak", 0)) if g.get("spot") == spot["id"] else 0
        run = {
            "streak": streak,
            "won": int(g.get("won", 0)) if g.get("spot") == spot["id"] else 0,
            "well": bool(g.get("well")) if g.get("spot") == spot["id"] else False,
            "next_boss": (streak + 1) % grd.BOSS_EVERY == 0,
            "to_boss": grd.BOSS_EVERY - streak % grd.BOSS_EVERY,
        }
    from app.play import away as away_

    return {
        "here": {**spot, "drops": grd.drops(spot)} if spot else None,
        "lair": lair_view(store),
        "run": run,
        "away": play.get("away"),
        "away_hours": away_.MAX_HOURS,
        "party_cp": grd.party_cp(party),
        "spots": seen,
        "boss_every": grd.BOSS_EVERY,
    }


async def grind_fight(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    """Take on the next fight at the spot the party stands on."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError(_core.fight_busy(play))
    spot = grd.spot_at(store, _core._party_hex(store))
    if not spot:
        raise _core.PlayError("There's no grind spot here")
    if not spot["foes"] and not spot.get("boss"):
        raise _core.PlayError("Nothing comes to this spot (its region has no foes listed)")
    if int(character.get("hp", 0)) <= 0:
        raise _core.PlayError("You're in no state to fight")
    g = _grind_state(play, spot["id"], spot["name"])
    trk.break_streak(play)  # a grind fight ends a run of story scenes
    number = int(g["streak"]) + 1
    rng = getattr(dice, "rng", None) or random.Random()
    specs = grd.fight_specs(spot, number, rng)
    boss = number % grd.BOSS_EVERY == 0 and bool(spot.get("boss"))
    level = grd.fight_level(spot, rng)
    fight = _new_card_fight(store, play, character, specs, dice, foe_level=level)
    fight.battle["grind"] = {
        "id": spot["id"],
        "name": spot["name"],
        "level": level,
        "hardest": spot["hardest"],
        "boss_fight": boss,
        "boss_name": spot["boss"]["name"] if spot.get("boss") else "",
    }
    play["turn"] += 1
    play["pending_check"] = None
    what = f"{spot['boss']['name']}, the spot's boss" if boss else "the next wave"
    store.add_message(
        "combat",
        f"{spot['name']}, fight {number} in a row: {what} comes at you.",
        {"grind": spot["id"], "number": number},
        play["turn"],
    )
    _open_fight(store, play, character, fight)
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    return await _finish(llm, store, play, character)


async def boss_fight(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    """Challenge the great foe whose lair the party stands in."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError(_core.fight_busy(play))
    boss = bosses.at(store, _core._party_hex(store))
    if not boss:
        raise _core.PlayError("There's no lair here")
    if not boss["alive"]:
        raise _core.PlayError(f"The lair stands empty since {boss['name']} fell; something new will claim it soon")
    if int(character.get("hp", 0)) <= 0:
        raise _core.PlayError("You're in no state to fight")
    fight = _new_card_fight(store, play, character, [bosses.spec(boss)], dice, foe_level=boss["level"])
    fight.battle["world_boss"] = {
        k: boss[k] for k in ("id", "name", "title", "level", "world", "attack_name")
    }
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message(
        "combat",
        f"You enter the lair of {boss['name']}, {boss['title']}.",
        {"boss": boss["id"]},
        play["turn"],
    )
    _open_fight(store, play, character, fight)
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    return await _finish(llm, store, play, character)


def _town_here(store: WorldStore) -> dict[str, Any] | None:
    here = _core._party_hex(store)
    return next((e for e in store.list_entities("settlement") if here and e["data"].get("hex") == list(here)), None)


async def raid_defend(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    """Stand against the raid announced on the town the party is in."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError(_core.fight_busy(play))
    town = _town_here(store)
    raid = raids_.at(store, town["id"]) if town else None
    if not town or not raid:
        raise _core.PlayError("No raid is coming to this place")
    if int(character.get("hp", 0)) <= 0:
        raise _core.PlayError("You're in no state to fight")
    rng = getattr(dice, "rng", None) or random.Random()
    fight = _new_card_fight(store, play, character, raids_.foes(store, town, raid, rng), dice,
                            foe_level=int(character.get("level", 1)))  # fmt: skip
    fight.battle["raid"] = {"town_id": town["id"], "name": town["name"]}
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message("combat", f"The raiders come at {town['name']}, and you stand in their way.", {"raid": town["id"]}, play["turn"])
    _open_fight(store, play, character, fight)
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    return await _finish(llm, store, play, character)


async def mythic_fight(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    """Challenge the mythic beast whose lair the party stands in."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError(_core.fight_busy(play))
    lair = mnt.mythic_at(store, _core._party_hex(store))
    if not lair:
        raise _core.PlayError("No mythic beast lives here")
    if character["id"] in (store.get_world_meta("mythic_won") or {}).get(lair["id"], []):
        raise _core.PlayError(f"{lair['name']} already bowed to you")
    spec = {"name": lair["name"], "threat": "boss", "count": 1, "description": lair["description"],
            "attack_name": lair["attack_name"], "hp_mult": mnt.MYTHIC_HP}  # fmt: skip
    fight = _new_card_fight(store, play, character, [spec], dice, foe_level=lair["level"])
    fight.battle["mythic_mount"] = {k: lair[k] for k in ("id", "name", "description")}
    play["turn"] += 1
    play["pending_check"] = None
    store.add_message("combat", f"{lair['name']} rears up. Only one who masters it can ride it.", {"mythic": lair["id"]}, play["turn"])
    _open_fight(store, play, character, fight)
    if fight.status != "active":
        await _end_combat(llm, store, play, character, fight, dice)
    return await _finish(llm, store, play, character)


def lair_view(store: WorldStore) -> dict[str, Any] | None:
    """The great foe whose lair the party stands in, if any."""
    boss = bosses.at(store, _core._party_hex(store))
    if not boss:
        return None
    return {**bosses.marker(boss), "description": boss["description"], "region": boss["region"]}


def grind_well(store: WorldStore, dice: Dice) -> dict[str, Any]:
    """Drink from a charged well: a short rest for the party that doesn't count against the
    day's two."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    spot = grd.spot_at(store, _core._party_hex(store))
    g = play.get("grind") or {}
    if not spot or g.get("spot") != spot["id"] or not g.get("well"):
        raise _core.PlayError(f"The well isn't full: beat {grd.BOSS_EVERY} fights in a row here to fill it")
    parts = _hero._breather(store, play, character, dice)
    g["well"] = False
    play["turn"] += 1
    store.add_message(
        "rest",
        f"You drink from the well at {spot['name']}. " + ("; ".join(parts) + "." if parts else "Nobody needed it."),
        {"short": True, "grind": spot["id"]},
        play["turn"],
    )
    store.set_meta("play", play)
    return _core.view(store)
