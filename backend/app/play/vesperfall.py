"""Vesperfall, a district of the starting settlement.

Shared decisions and unsecured spoils belong to the adventure. The personal
stash, mining timer and rolled gear belong to each hero. Only the server rolls
or grants rewards. Movement within the scene is cosmetic.
"""

from __future__ import annotations

import time

from app.llm.client import LLMError
from app.llm.fake import FakeLLMService
from app.play import chronicle
from app.play.cards import catalog, rewards
from app.play.dm import dm_scene
from app.play.hubs import core, fights
from app.rules import items
from app.skills import catalog as skills

# Each blessing adds a card to the combat copies of the decks, never to the sheets.
BLESSINGS = {
    "knell": ("First Knell", "Mark a foe and draw a card. Follow-up hits the mark harder."),
    "echo": ("Hollow Echo", "Strike a foe twice. Follow-up on a marked foe."),
    "choir": ("Choir of Ash", "Give every ally Ward. Draw a card."),
    "toll": ("Last Toll", "Strike all foes. Fades after use."),
    "mercy": ("Pilgrim’s Mercy", "Heal one ally and grant Guard. Fades after use."),
}


def blessing(key, level):
    n = max(1, round(3 * catalog.power(level)))
    hit = {"do": "damage", "amount": n}
    draw = {"do": "draw", "n": 1}
    kind, target, effects, tags = {
        "knell": ("attack", "foe", [hit, draw], ["setup", "reach"]),
        "echo": ("attack", "foe", [hit, hit], ["followup", "reach"]),
        "choir": ("spell", "all_allies", [{"do": "ward", "amount": n}, draw], []),
        "toll": ("spell", "all_foes", [{"do": "damage", "amount": 2 * n}], ["fade"]),
        "mercy": ("spell", "ally", [{"do": "heal", "amount": n}, {"do": "guard", "amount": n}], ["fade"]),
    }[key]
    return catalog.card(
        "vesper:" + key, BLESSINGS[key][0], kind, 1, target, effects, ["opening", *tags], source="Abbey"
    )


def at_gate(store):
    return core._party_hex(store) == (store.get_meta("start") or {}).get("hex")


def _profile(hero):
    return hero.setdefault("vesper", {"ore": 0, "hunts": 0, "clears": 0, "silver": 0})


def _cloak(hero, rng, source, bonus=0):
    ward = rng.randint(1 + bonus, 6)
    guard = rng.randint(1 + bonus, 6)
    name = "Saint’s Wake" if ward + guard >= 11 else "Vigil Mantle" if ward >= guard else "Bellkeeper’s Shroud"
    level = int(hero.get("level", 1))
    rarity = "epic" if level >= 16 and ward + guard >= 10 else "rare" if level >= 6 else "common"
    garment = items.make_item(
        "mantle",
        name,
        rarity,
        f"{source} · Opening Ward {ward}/6 and Guard {guard}/6",
        level=level,
        source="vesperfall",
    )
    garment["bell_roll"] = {"ward": ward, "guard": guard, "origin": source}
    return garment


def _award(hero, item):
    items.add_item(hero, item)
    _profile(hero)["last"] = item["id"]


def _say(store, play, message, kind="quest"):
    play["turn"] += 1
    play["vesper"]["notice"] = message
    store.add_message(kind, message, {"district": "Vesperfall"}, play["turn"])


def _extract(store, play, heroes, rng, victory=False):
    district = play["vesper"]
    run = district.pop("run")
    gold = run["gold"] + (45 if victory else 0)
    for hero in heroes:
        h = _profile(hero)
        hero["gold"] = hero.get("gold", 0) + gold
        if run["gold"]:
            _award(hero, _cloak(hero, rng, "Abbey of the Silent Bell", 3 if victory else 1))
        if victory:
            h["clears"] += 1
            rewards.offer(hero, "quest", rng)
        core._save_character(store, hero)
    if victory and district.get("clue") and not district.get("voices"):
        district["voices"] = True
        _say(
            store, play, "Mara sings the missing verse. For the first time in years, the children sing back.", "dm"
        )
    if victory:
        chronicle.record(
            store,
            "vesperfall",
            ", ".join(h["name"] for h in heroes)
            + " silenced the Bell of Vesperfall by way of the "
            + run["route"]
            + ".",
        )
    prize = " and a rolled mantle" if run["gold"] else ""
    _say(
        store,
        play,
        (
            "The children sing again. "
            if victory and district.get("voices")
            else "The great bell falls silent. "
            if victory
            else "You leave the abbey. "
        )
        + f"Each hero banks {gold} gold{prize}."
        + (" Choose a permanent card in Deck." if victory else ""),
    )


def resolve(store, play, character, fight, dice):
    """Settle one marked encounter, including timer and away-player endings."""
    district = play["vesper"]
    run = district.get("run")
    kind = fight.battle["vesper"]
    rng = dice.rng
    heroes = [character, *core._fellows(store, character)]
    company = heroes + core._party(store, play)
    for h in company:
        h["hp"] = max(1, h["hp"])
        if fight.status == "victory":
            h["xp"] = h.get("xp", 0) + fight.xp_total
        core._save_character(store, h)
    if fight.status != "victory":
        district.pop("run", None)
        _say(
            store,
            play,
            "The bells chase you out. Your gear and gold are safe."
            + (" Unbanked spoils and blessings are lost." if run else ""),
        )
    elif kind == "hunt":
        for h in heroes:
            data = _profile(h)
            data["hunts"] += 1
            data["silver"] += 1
            h["gold"] = h.get("gold", 0) + 5
            if data["hunts"] % 3 == 0 or rng.random() < 0.25:
                _award(h, _cloak(h, rng, "Vesperfall churchyard"))
            core._save_character(store, h)
        _say(
            store,
            play,
            f"Churchyard cleared. Each hero earns {fight.xp_total} XP, 5 gold and a bell fragment. Check your spoils.",
        )
    elif kind == "boss":
        _extract(store, play, heroes, rng, True)
    else:
        run["gold"] += 30 if kind == "crypt" else 15
        run["route"] = kind
        run["stage"] = "draft"
        run["offer"] = rng.sample(list(BLESSINGS), 3)
        if kind == "shrine":
            for h in company:
                h["hp"] = min(h["max_hp"], h["hp"] + max(1, h["max_hp"] // 3))
                core._save_character(store, h)
        _say(store, play, f"The {kind} is clear. Choose another card or take your spoils home.")
    play.update(mode="explore", combat=None)
    store.log_event("combat_ended", {"status": fight.status, "vesper": kind})


async def investigate(store, play, hero, llm, text):
    if not text.strip():
        raise core.PlayError("Tell the innkeeper what you try.")
    district = play["vesper"]
    if district.get("clue"):
        raise core.PlayError("You already know the missing verse.")
    line = "Mara turns her cup upside down. Three taps, then silence. “The bell stole our children’s voices. Sing the missing verse and the dead cannot answer.”"
    if not isinstance(llm, FakeLLMService):
        try:
            scene = await dm_scene(
                llm,
                store,
                hero,
                core._party_hex(store),
                "In Vesperfall, a district of the starting town, the bell has stolen the children's voices. "
                "The hero investigates at Mara's inn. Respond specifically to their approach in two sentences. "
                "Mara reveals the missing verse that wards off the abbey's curse. No items or new checks. "
                "The hero's action follows: " + text,
            )
            line = scene.narration or line
        except LLMError:
            pass
    _say(store, play, text, "player")
    district["clue"] = True
    _say(store, play, line + "  •  Missing verse learned. Start each abbey fight with 3 extra Ward.", "dm")


FOES = {
    "hunt": ("Hollow Sexton", "standard", "Rusted chime"),
    "crypt": ("The Drowned Choir", "elite", "Poisoned hymn"),
    "shrine": ("Ash Pilgrim", "standard", "Burning censer"),
    "boss": ("Abbot of the Ninth Bell", "boss", "Peal of ruin"),
}


async def act(store, llm, dice, action, choice, revision):
    play, hero = core._require(store)
    if not at_gate(store):
        raise core.PlayError("Return to your starting settlement to enter Vesperfall.")
    if (
        play.get("combat")
        or play.get("challenge")
        or play.get("pending_check")
        or play.get("delve")
        or (play.get("away") or {}).get("status") == "active"
    ):
        raise core.PlayError("Finish your current encounter first.")
    district = play.setdefault("vesper", {})
    if revision != district.get("revision", 0):
        raise core.PlayError("Your party just moved. Reopen the district to get the latest state.")
    district["revision"] = revision + 1
    run = district.get("run")
    profile = _profile(hero)
    rng = dice.rng
    allowed = {
        "entry": {"draft", "extract"},
        "fork": {"crypt", "shrine", "extract"},
        "draft": {"draft", "extract"},
        "altar": {"boss", "extract"},
    }
    if action not in (
        allowed[run["stage"]] if run else {"enter", "hunt", "mine", "forge", "ask", "share", "rest"}
    ):
        raise core.PlayError("That path is closed.")
    if action == "enter":
        district["run"] = {"stage": "entry", "gold": 0, "cards": [], "offer": rng.sample(list(BLESSINGS), 3)}
        _say(store, play, "The bell rings underground. Choose a blessing for your party’s opening hands.")
    elif action == "draft":
        if choice not in run["offer"]:
            raise core.PlayError("Choose an offered card.")
        run["cards"].append(choice)
        run.update(stage="fork" if run["stage"] == "entry" else "altar", offer=[])
        _say(store, play, f"{BLESSINGS[choice][0]} joins every hero’s deck until you leave.")
    elif action == "extract":
        _extract(store, play, [hero, *core._fellows(store, hero)], rng)
    elif action == "ask":
        await investigate(store, play, hero, llm, choice)
    elif action == "rest":
        if hero["hp"] >= hero["max_hp"]:
            raise core.PlayError("Already at full health.")
        cost = min(3, int(hero.get("gold", 0)))
        hero["gold"] = hero.get("gold", 0) - cost
        hero["hp"] = hero["max_hp"]
        _say(store, play, f"Mara binds {hero['name']}’s wounds for {cost} gold.")
    elif action == "mine":
        now = time.time()
        if now < profile.get("mine_at", 0):
            raise core.PlayError("The vein needs a few seconds to replenish.")
        profile["mine_at"] = now + 6
        xp = hero.setdefault("skill_xp", {})
        amount = 1 + int(rng.random() < skills.level_for(xp.get("mining", 0)) / 120)
        profile["ore"] += amount
        xp["mining"] = xp.get("mining", 0) + 12 * skills.pace(store)
        _say(store, play, f"{hero['name']} mined {amount} dusk ore. Take 3 ore and a bell fragment to the smith.")
    elif action == "forge":
        if profile["ore"] < 3 or profile["silver"] < 1:
            raise core.PlayError("You need three dusk ore and a bell fragment.")
        profile["ore"] -= 3
        profile["silver"] -= 1
        xp = hero.setdefault("skill_xp", {})
        xp["smithing"] = xp.get("smithing", 0) + 35 * skills.pace(store)
        item = _cloak(hero, rng, "Vesperfall forge", 2)
        _award(hero, item)
        _say(store, play, f"{hero['name']} forged {item['name']}. Compare the rolls in Spoils.")
    elif action == "share":
        item = next((i for i in hero["inventory"] if i["id"] == choice and i.get("bell_roll")), None)
        if not item:
            raise core.PlayError("That mantle is no longer in your pack.")
        _say(store, play, f"{hero['name']} shows the party {item['name']} · {item['description']}", "loot")
    else:
        name, threat, attack = FOES[action]
        if action == "hunt" and (profile["hunts"] + 1) % 3 == 0:
            name, threat = "Grave Prior", "elite"
        spec = {"name": name, "count": 1, "attack_name": attack, "threat": threat, "description": attack}
        members = [hero, *core._fellows(store, hero)]
        level = max(1, round(sum(h.get("level", 1) for h in members) / len(members)))
        fight = fights._new_card_fight(store, play, hero, [spec], dice, foe_level=level, vesper=action)
        play["turn"] += 1
        fights._open_fight(store, play, hero, fight)
        if fight.status != "active":
            await fights._end_combat(llm, store, play, hero, fight, dice)
    core._save_character(store, hero)
    store.set_meta("play", play)
    return core.view(store)
