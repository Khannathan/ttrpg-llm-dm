from conftest import as_hero
import random
import time

import pytest
from fastapi.testclient import TestClient

from app.llm.fake import FakeLLMService
from app.play import combat as cmb
from app.play.dm import DMTurn, check_label, check_modifier
from app.rules.dice import Dice


def sheet(**kw):
    abilities = {
        a: {"score": 14, "mod": 2} for a in ["STR", "DEX", "CON", "INT", "WIS", "CHA"]
    }
    return {
        "id": "pc:test",
        "name": "Test",
        "level": 1,
        "hp": 12,
        "max_hp": 12,
        "armor_class": 12,
        "initiative": 2,
        "proficiency_bonus": 2,
        "abilities": abilities,
        "class_role": "martial",
        "primary_abilities": ["STR"],
        **kw,
    }


def test_attack_profiles_follow_class_role():
    s = sheet()
    s["abilities"]["INT"] = {"score": 18, "mod": 4}
    assert cmb.player_attack_profile(s)["damage"] == "1d8+2"
    caster = cmb.player_attack_profile(
        {**s, "class_role": "caster", "primary_abilities": ["INT"]}
    )
    assert (
        caster["attack_bonus"] == 6
        and caster["ranged"]
        and caster["damage"] == "1d10+4"
    )


def test_budget_downgrades_and_caps():
    specs = [
        {"name": "Dragon", "threat": "boss", "count": 3},
        {"name": "Rat", "threat": "minion", "count": 9},
    ]
    fitted = cmb.fit_budget(specs, level=1)
    assert len(fitted) <= cmb.MAX_ENEMIES
    assert (
        sum(cmb.THREATS[e["threat"]]["xp"] for e in fitted) <= cmb.XP_BUDGET_PER_LEVEL
    )

    def tiers(specs, level=1, health=1.0):
        return [e["threat"] for e in cmb.fit_budget(specs, level, health=health)]

    # A lone level 1 hero faces two minions at most, or one standard foe.
    assert tiers([{"name": "Rat", "threat": "minion", "count": 6}]) == ["minion"] * 2
    assert tiers([{"name": "Ogre", "threat": "elite", "count": 1}]) == ["standard"]
    # Wounded heroes get an easier fight; higher levels allow more.
    assert tiers([{"name": "Ogre", "threat": "standard", "count": 1}], health=0.3) == [
        "minion"
    ]
    assert len(tiers([{"name": "Rat", "threat": "minion", "count": 6}], level=4)) >= 4
    # Unknown tiers fall back to standard.
    assert (
        cmb.fit_budget([{"name": "X", "threat": "god", "count": 1}], 1)[0]["threat"]
        == "standard"
    )


def test_a_fight_runs_to_an_end():
    for seed in range(20):
        dice = Dice(random.Random(seed))
        fight = cmb.start_combat(
            dice, sheet(), [{"name": "Bandit", "threat": "minion", "count": 2}]
        )
        assert [c.name for c in fight.combatants[1:]] == ["Bandit 1", "Bandit 2"]
        assert fight.log[0]["type"] == "initiative"
        for _ in range(100):
            if fight.status != "active":
                break
            assert fight.current.side == "party"
            cmb.player_action(dice, fight, "attack")
        assert fight.status in ("victory", "defeat")
        # Round-trips through JSON storage.
        assert cmb.Combat.from_dict(fight.to_dict()).status == fight.status
        for e in fight.log:
            assert cmb.describe_log_entry(e)


def test_cant_act_out_of_turn_or_after_the_end():
    dice = Dice(random.Random(1))
    fight = cmb.start_combat(
        dice, sheet(), [{"name": "Rat", "threat": "minion", "count": 1}]
    )
    fight.status = "victory"
    with pytest.raises(ValueError):
        cmb.player_action(dice, fight, "attack")


def test_check_modifiers():
    s = {"skills": {"Sleight of Hand": 5}, "abilities": {"STR": {"mod": 3}}}
    assert check_label("sleight_of_hand") == "Sleight of Hand"
    assert check_modifier(s, "sleight_of_hand") == 5
    assert check_modifier(s, "strength") == 3


# ---- the play API, with a scripted DM ---------------------------------------------


class ScriptedDM(FakeLLMService):
    """The fake model, except DM turns come from a queue the test fills."""

    def __init__(self):
        super().__init__(seed=5)
        self.turns: list[dict] = []
        self.prompts: list[str] = []

    async def generate_json(self, role, schema, messages, *, temperature=None):
        if issubclass(schema, DMTurn):
            self.prompts.append(messages[-1]["content"])
            turn = self.turns.pop(0) if self.turns else quiet_turn("The road is quiet.")
            if "companions" in schema.model_fields:
                turn = {"companions": [], **turn}
            return schema.model_validate(turn)
        return await super().generate_json(
            role, schema, messages, temperature=temperature
        )


def quiet_turn(text, **kw):
    base = {
        "narration": text,
        "needs_check": False,
        "check": {
            "skill": "perception",
            "dc": 10,
            "reason": "notice",
            "mode": "normal",
        },
        "start_combat": False,
        "enemies": [],
        "items_found": [],
        "reputation": [],
        "names_used": [],
        "suggestions": ["Look around"],
    }
    return {**base, **kw}


@pytest.fixture
def game(monkeypatch):
    monkeypatch.setenv("TTRPG_FAKE_LLM", "1")
    from app.main import app

    with TestClient(app) as client:
        wid = client.post(
            "/api/worlds",
            json={"prompt": "a world of rivers", "world_size": "small", "seed": 3},
        ).json()["world_id"]
        for _ in range(200):
            if client.get(f"/api/worlds/{wid}").json()["status"] == "ready":
                break
            time.sleep(0.05)
        opts = client.get(f"/api/worlds/{wid}/character-options").json()
        pc = client.post(
            f"/api/worlds/{wid}/characters",
            json={
                "name": "Ysolde",
                "race_id": opts["races"][0]["id"],
                "class_id": opts["classes"][0]["id"],
                "alignment": "neutral good",
                "method": "standard_array",
                "base_scores": dict(zip(opts["abilities"], opts["standard_array"])),
                "skills": ["Perception", "Stealth", "Sleight of Hand"],
            },
        ).json()
        dm = ScriptedDM()
        app.state.app.llm = dm
        yield client, wid, pc, dm


def test_start_shows_the_opening(game):
    client, wid, pc, _ = game
    assert client.get(f"/api/worlds/{wid}/play").json()["active"] is False
    state = client.post(
        f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]}
    ).json()
    assert state["active"] and state["play"]["mode"] == "explore"
    assert state["messages"][0]["kind"] == "dm" and state["messages"][0]["text"]
    assert state["play"]["suggestions"]  # the opening hooks
    assert state["character"]["class_role"]
    again = client.post(
        f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]}
    )
    assert again.status_code == 400
    assert (
        client.post(
            f"/api/worlds/{wid}/play/start",
            json={"character_id": pc["id"], "restart": True},
        ).status_code
        == 200
    )


def test_checks_are_rolled_by_the_game(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    assert (
        client.post(f"/api/worlds/{wid}/play/roll").status_code == 400
    )  # nothing to roll yet
    dm.turns.append(
        quiet_turn(
            "The lock is old but stubborn.",
            needs_check=True,
            check={
                "skill": "Sleight of Hand",
                "dc": 13,
                "reason": "pick the lock",
                "mode": "advantage",
            },
        )
    )
    state = client.post(
        f"/api/worlds/{wid}/play/act", json={"text": "I pick the lock"}
    ).json()
    check = state["play"]["pending_check"]
    assert check["label"] == "Sleight of Hand" and check["dc"] == 13
    assert check["modifier"] == state["character"]["skills"]["Sleight of Hand"]
    assert [m["kind"] for m in state["messages"][-2:]] == ["player", "dm"]

    dm.turns.append(quiet_turn("The tumblers fall into place, or don't."))
    state = client.post(f"/api/worlds/{wid}/play/roll").json()
    roll = next(m for m in state["messages"] if m["kind"] == "roll")
    assert roll["data"]["roll"]["expression"].startswith("2d20kh1")
    assert roll["data"]["success"] == (roll["data"]["roll"]["total"] >= 13)
    assert ("SUCCESS" if roll["data"]["success"] else "FAILURE") in dm.prompts[-1]
    assert state["play"]["pending_check"] is None


def test_a_fight_from_start_to_finish(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    enemy = {
        "name": "Bandit",
        "threat": "minion",
        "count": 1,
        "description": "A thug",
        "attack_name": "a club",
        "ranged": False,
    }
    dm.turns.append(quiet_turn("A bandit lunges!", start_combat=True, enemies=[enemy]))
    state = client.post(
        f"/api/worlds/{wid}/play/act", json={"text": "I insult the bandit"}
    ).json()
    if state["play"]["mode"] == "combat":
        fight = state["combat"]
        assert fight["current"] == "pc" and len(fight["combatants"]) == 2
        target = next(c["id"] for c in fight["combatants"] if c["side"] == "enemy")
        for _ in range(60):
            state = client.post(
                f"/api/worlds/{wid}/play/combat",
                json={"action": "attack", "target_id": target},
            ).json()
            if state["play"]["mode"] == "explore":
                break
    assert state["play"]["mode"] == "explore" and state["combat"] is None
    end = next(
        m
        for m in reversed(state["messages"])
        if m["kind"] == "combat" and m["data"].get("event") == "end"
    )
    if end["data"]["status"] == "victory":
        assert state["character"]["xp"] == 25
    else:
        assert state["character"]["hp"] == 1
    # The DM narrates the aftermath (any loot is listed after it).
    assert [m for m in state["messages"] if m["kind"] != "loot"][-1]["kind"] == "dm"
    assert (
        client.post(
            f"/api/worlds/{wid}/play/combat", json={"action": "attack"}
        ).status_code
        == 400
    )


def test_travel_moves_the_party_and_clears_fog(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    m = client.get(f"/api/worlds/{wid}/map").json()
    here = m["party"]["hex"]
    land = {
        (h["col"], h["row"])
        for h in m["hexes"]
        if h["terrain"] not in ("ocean", "shallows")
    }
    far = max(
        (tuple(h) for h in m["revealed"] if tuple(h) in land),
        key=lambda h: abs(h[0] - here[0]) + abs(h[1] - here[1]),
    )
    preview = client.get(
        f"/api/worlds/{wid}/play/route", params={"col": far[0], "row": far[1]}
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["days"] >= 1 and preview.json()["path"][0] == here

    dm.turns.append(quiet_turn("You arrive."))
    before = len(m["revealed"])
    state = client.post(
        f"/api/worlds/{wid}/play/travel", json={"hex": list(far)}
    ).json()
    travel = next(m for m in state["messages"] if m["kind"] == "travel")
    assert state["clock"]["day"] == 1  # the world's clock runs in real time, not with journeys
    assert state["party"]["hex"] == travel["data"]["path"][-1]
    assert len(client.get(f"/api/worlds/{wid}/map").json()["revealed"]) >= before

    hidden = next(
        h
        for h in land
        if [h[0], h[1]] not in client.get(f"/api/worlds/{wid}/map").json()["revealed"]
    )
    bad = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": list(hidden)})
    assert bad.status_code == 400


def test_rest_heals_once_a_day(game):
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    from app.main import app

    store = app.state.app.worlds.open(wid)
    c = store.get_character(pc["id"])
    store.put_character(
        c["name"],
        {
            **{
                k: v
                for k, v in c.items()
                if k not in ("id", "owner", "name", "created_at")
            },
            "hp": 1,
        },
        character_id=c["id"],
    )
    state = client.post(f"/api/worlds/{wid}/play/rest").json()
    assert state["character"]["hp"] == state["character"]["max_hp"]
    # The rest note, then possibly news of the world (which ticks on each rest).
    after = [m["kind"] for m in state["messages"]][-2:]
    assert state["clock"]["day"] == 1 and "rest" in after and set(after) <= {"rest", "news", "dm"}
    assert state["long_rest_ready"] is False
    again = client.post(f"/api/worlds/{wid}/play/rest")
    assert again.status_code == 400 and "tomorrow" in again.json()["detail"]
    from app.play import clock

    clock.advance(store, clock.REAL_SECONDS_PER_DAY)  # an hour of real time later
    assert client.post(f"/api/worlds/{wid}/play/rest").status_code == 200


def test_the_dm_reveals_codex_entries(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    from app.main import app

    store = app.state.app.worlds.open(wid)
    away = next(t for t in store.list_entities("settlement") if t["data"].get("npcs_pending"))
    npc_id = store.put_entity("npc", "Quillon Darrow", {"occupation": "ferryman", "settlement_id": away["id"]})
    store.add_lore("Quillon Darrow", "npc", "A ferryman.", entity_id=npc_id, discovered=False)
    lore = {e["title"] for e in client.get(f"/api/worlds/{wid}/lore").json()}
    assert "Quillon Darrow" not in lore
    npc = {"name": "Quillon Darrow"}
    dm.turns.append(
        quiet_turn(f"{npc['name']} waves at you.", names_used=[npc["name"]])
    )
    state = client.post(
        f"/api/worlds/{wid}/play/act", json={"text": "I wave back"}
    ).json()
    assert any(
        m["kind"] == "discovery" and npc["name"] in m["text"] for m in state["messages"]
    )
    assert npc["name"] in {
        e["title"] for e in client.get(f"/api/worlds/{wid}/lore").json()
    }


def test_older_events_fold_into_a_summary(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    for i in range(12):
        client.post(f"/api/worlds/{wid}/play/act", json={"text": f"I do thing {i}"})
    from app.main import app

    summary = app.state.app.worlds.open(wid).get_meta("summary")
    assert summary and summary["text"] and summary["upto_id"] > 0
    # The prompt now carries the summary instead of every old message.
    assert "STORY SO FAR" in dm.prompts[-1] and "thing 0" not in dm.prompts[-1]


def test_heroes_start_with_gear_and_can_equip_it(game):
    client, wid, pc, _ = game
    state = client.post(
        f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]}
    ).json()
    inv = state["character"]["inventory"]
    assert any(i["equipped"] and i["kind"] == "weapon" for i in inv)
    weapon = next(i for i in inv if i["equipped"] and i["kind"] == "weapon")
    state = client.post(
        f"/api/worlds/{wid}/play/equip", json={"item_id": weapon["id"], "equip": False}
    ).json()
    assert not any(
        i["equipped"] and i["kind"] == "weapon" for i in state["character"]["inventory"]
    )
    bad = client.post(f"/api/worlds/{wid}/play/use", json={"item_id": weapon["id"]})
    assert bad.status_code == 400


def test_the_dm_can_hand_over_items_but_not_treasure_hoards(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    dm.turns.append(
        quiet_turn(
            "The old soldier presses a blade and a suit of plate into your hands.",
            items_found=[
                {
                    "name": "Corporal's dagger",
                    "base": "dagger",
                    "description": "Worn smooth.",
                },
                {
                    "name": "Royal plate",
                    "base": "plate",
                    "description": "Far too fine.",
                },
            ],
        )
    )
    state = client.post(
        f"/api/worlds/{wid}/play/act", json={"text": "I help the soldier"}
    ).json()
    names = [i["name"] for i in state["character"]["inventory"]]
    assert "Corporal's dagger" in names and "Royal plate" not in names
    dagger = next(
        i for i in state["character"]["inventory"] if i["name"] == "Corporal's dagger"
    )
    assert dagger["damage"] == "1d4" and dagger["rarity"] == "common"
    assert state["messages"][-1]["kind"] == "loot"


def test_shopping_in_town(game):
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    shop = client.get(f"/api/worlds/{wid}/play/shop")
    assert shop.status_code == 200, shop.text
    shop = shop.json()
    assert shop["items"] and shop["name"]
    rations = next(i for i in shop["items"] if i["base"] == "rations")
    state = client.get(f"/api/worlds/{wid}/play").json()
    gold = state["character"]["gold"]
    done = client.post(
        f"/api/worlds/{wid}/play/shop/buy", json={"item_id": rations["id"], "qty": 3}
    ).json()
    paid = rations["price"] * 3
    assert done["state"]["character"]["gold"] == gold - paid
    assert (
        done["state"]["messages"][-1]["text"]
        == f"You buy 3 × Rations (1 day) for {paid} gold."
    )
    expensive = max(shop["items"], key=lambda i: i["price"])
    if expensive["price"] > gold:
        assert (
            client.post(
                f"/api/worlds/{wid}/play/shop/buy", json={"item_id": expensive["id"]}
            ).status_code
            == 400
        )
    # Sell the starting weapon at half price.
    weapon = next(
        i for i in done["state"]["character"]["inventory"] if i["kind"] == "weapon"
    )
    sold = client.post(
        f"/api/worlds/{wid}/play/shop/sell", json={"item_id": weapon["id"]}
    ).json()
    offer = done["shop"]["sell_prices"][weapon["id"]]
    assert sold["state"]["character"]["gold"] == gold - paid + offer
    assert any(i["name"] == weapon["name"] for i in sold["shop"]["items"])
    if shop["can_write_specials"]:
        specials = client.post(f"/api/worlds/{wid}/play/shop/specials").json()
        assert specials["items"][0]["rarity"] in ("uncommon", "rare")
        assert client.post(f"/api/worlds/{wid}/play/shop/specials").status_code == 400


def rep_turn(text, *changes):
    return quiet_turn(
        text,
        reputation=[{"who": w, "change": c, "reason": r} for w, c, r in changes],
    )


def test_price_factor():
    from app.play import reputation as rep

    assert rep.price_factor(0) == 1
    assert rep.price_factor(100) == 0.75 and rep.price_factor(-100) == 1.25
    assert rep.tier(65) == "revered" and rep.tier(-70) == "hated"
    assert rep.tier(0) == "neutral" and rep.fame(35) == "well known"


def test_deeds_change_standing_and_ripple(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    town = client.get(f"/api/worlds/{wid}/play/shop").json()["settlement"]
    before = {
        r["name"]: r for r in client.get(f"/api/worlds/{wid}/play/standing").json()
    }
    start = before[town]["affinity"] if town in before else None
    dm.turns.append(
        rep_turn(
            "The town cheers.", (town, 3, "you saved the mill"), ("Nobody", 2, "x")
        )
    )
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I fix it"}).json()
    notes = [m for m in state["messages"] if m["kind"] == "reputation"]
    assert len(notes) == 1 and town in notes[0]["text"] and "+12" in notes[0]["text"]
    rows = {r["name"]: r for r in client.get(f"/api/worlds/{wid}/play/standing").json()}
    row = rows[town]
    if start is not None:
        assert row["affinity"] == start + 12
    assert row["history"][-1]["note"] == "you saved the mill"
    assert row["notoriety"] >= 6

    # Wronging a member of a faction costs you with the whole faction.
    npcs = client.get(f"/api/worlds/{wid}/entities", params={"kind": "npc"}).json()
    npc = next((n for n in npcs if n["data"].get("faction_id")), None)
    assert npc
    if npc:
        faction = client.get(
            f"/api/worlds/{wid}/entities/{npc['data']['faction_id']}"
        ).json()
        f_before = rows.get(faction["name"], {}).get("affinity")
        dm.turns.append(rep_turn("They glare.", (npc["name"], -2, "you insulted them")))
        client.post(f"/api/worlds/{wid}/play/act", json={"text": "I insult them"})
        rows = {
            r["name"]: r for r in client.get(f"/api/worlds/{wid}/play/standing").json()
        }
        assert rows[npc["name"]]["history"][-1]["change"] == -8
        assert (
            rows[faction["name"]]["history"][-1]["note"] == "word of you insulted them"
        )
        if f_before is not None:
            assert rows[faction["name"]]["affinity"] == f_before - 4


def test_hated_towns_refuse_trade_and_recruits(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    shop = client.get(f"/api/worlds/{wid}/play/shop").json()
    town = shop["settlement"]
    assert shop["terms"]["buy"] >= 0.75
    for _ in range(4):
        dm.turns.append(rep_turn("Doors slam.", (town, -3, "you set fires")))
        client.post(f"/api/worlds/{wid}/play/act", json={"text": "I burn things"})
    assert client.post(f"/api/worlds/{wid}/play/companion/find").status_code == 400
    wary = client.get(f"/api/worlds/{wid}/play/shop")
    if wary.status_code == 200:
        assert wary.json()["terms"]["buy"] > 1
    for _ in range(2):  # hated, but not yet so hated that the watch attacks on sight
        dm.turns.append(rep_turn("Doors slam.", (town, -3, "you set fires")))
        client.post(f"/api/worlds/{wid}/play/act", json={"text": "I burn things"})
    refused = client.get(f"/api/worlds/{wid}/play/shop")
    assert refused.status_code == 400 and "deal" in refused.text
    dm.turns.append(quiet_turn("Silence."))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I wait"})
    assert "STANDING" in dm.prompts[-1] and "hostile" in dm.prompts[-1]


# ---- companions ---------------------------------------------------------------------


def companion_turn(text, approval=0, says="Hm.", **kw):
    return {**quiet_turn(text, **kw), "companions": [{"who": "", "says": says, "approval": approval}]}


def recruit(client, wid):
    state = client.post(f"/api/worlds/{wid}/play/companion/find")
    assert state.status_code == 200, state.text
    cand = state.json()["candidate"]
    assert cand["owner"] == "ai" and cand["companion"]["status"] == "candidate"
    assert cand["companion"]["goal"] and len(cand["companion"]["likes"]) >= 2
    assert cand["max_hp"] >= 1 and any(i["equipped"] for i in cand["inventory"])
    return client.post(f"/api/worlds/{wid}/play/companion/recruit").json()


def test_recruit_a_companion(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    first = client.post(f"/api/worlds/{wid}/play/companion/find").json()["candidate"]
    # Turning someone down removes them; asking again finds someone new.
    state = client.post(f"/api/worlds/{wid}/play/companion/part", json={}).json()
    assert state["candidate"] is None
    assert client.get(f"/api/worlds/{wid}/characters/{first['id']}").status_code == 404
    state = recruit(client, wid)
    assert (
        len(state["companions"]) == 1
        and state["companions"][0]["companion"]["status"] == "active"
    )
    kinds = [m["kind"] for m in state["messages"][-2:]]
    assert kinds == ["companion_joined", "companion"]
    # A second can join, and a third; then the party of four is full.
    state = recruit(client, wid)
    assert len(state["companions"]) == 2
    a, b = state["companions"]
    assert b["companion"]["bonds"][a["id"]] == state["companions"][1]["companion"]["bonds"][a["id"]]
    assert a["id"] in b["companion"]["bonds"] and b["id"] in a["companion"]["bonds"]
    state = recruit(client, wid)
    assert len(state["companions"]) == 3
    assert client.post(f"/api/worlds/{wid}/play/companion/find").status_code == 400


def test_companion_reacts_and_can_leave(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    state = recruit(client, wid)
    buddy = state["companions"][0]
    start = buddy["companion"]["approval"]
    dm.turns.append(
        companion_turn(
            "You share bread with the beggar.", approval=3, says="That was kind."
        )
    )
    state = client.post(
        f"/api/worlds/{wid}/play/act", json={"text": "I share my bread"}
    ).json()
    assert state["companions"][0]["companion"]["approval"] == start + 9
    assert any(
        m["kind"] == "companion" and m["text"] == "That was kind."
        for m in state["messages"]
    )
    # The DM sees the companion in its prompt, and is asked for their reaction.
    assert buddy["name"] in dm.prompts[-1] and "COMPANION" in dm.prompts[-1]

    # 19 approval; each cruel act costs 9. Six of them reach -35, a seventh -44: a warning.
    for _ in range(7):
        dm.turns.append(
            companion_turn("You kick the beggar.", approval=-3, says="Stop that.")
        )
        state = client.post(
            f"/api/worlds/{wid}/play/act", json={"text": "I kick the beggar"}
        ).json()
    assert any(m["kind"] == "companion_warn" for m in state["messages"])
    assert state["companions"]
    for _ in range(5):
        dm.turns.append(
            companion_turn("You kick the beggar again.", approval=-3, says="I'm done.")
        )
        state = client.post(
            f"/api/worlds/{wid}/play/act", json={"text": "I kick the beggar"}
        ).json()
        if not state["companions"]:
            break
    assert state["companions"] == []
    assert state["messages"][-1]["kind"] == "companion_left"


def test_companion_fights_beside_you(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    state = recruit(client, wid)
    enemy = {
        "name": "Bandit",
        "threat": "minion",
        "count": 2,
        "description": "",
        "attack_name": "a club",
        "ranged": False,
    }
    dm.turns.append(companion_turn("Bandits!", start_combat=True, enemies=[enemy]))
    state = client.post(
        f"/api/worlds/{wid}/play/act", json={"text": "I draw steel"}
    ).json()
    if state["play"]["mode"] == "combat":
        sides = [c["side"] for c in state["combat"]["combatants"]]
        assert sides.count("party") == 2
        for _ in range(60):
            assert "play" in state, state
            if state["play"]["mode"] != "combat":
                break
            assert state["combat"]["current"] == "pc"
            state = client.post(
                f"/api/worlds/{wid}/play/combat", json={"action": "attack"}
            ).json()
    assert state["play"]["mode"] == "explore"
    log = [
        m
        for m in state["messages"]
        if m["kind"] == "combat" and m["data"].get("type") in ("attack", "power")
    ]
    buddy = state["companions"][0]["name"] if state["companions"] else None
    if buddy:
        assert (
            any(buddy in (m["data"].get("attacker"), m["data"].get("actor")) for m in log)
            or len(log) < 3
        )
    assert state["character"]["hp"] >= 1
    rested = client.post(f"/api/worlds/{wid}/play/rest").json()
    assert all(c["hp"] == c["max_hp"] for c in rested["companions"])


def test_combat_with_an_ally_in_code():
    import random as _r

    from app.play import combat as cmb
    from app.rules.dice import Dice

    hero = sheet()
    ally = {
        **sheet(),
        "id": "pc:ally",
        "name": "Ally",
        "inventory": [
            {
                "id": "p1",
                "kind": "consumable",
                "heal": "2d4+2",
                "qty": 2,
                "equipped": False,
            }
        ],
    }
    for seed in range(30):
        dice = Dice(_r.Random(seed))
        fight = cmb.start_combat(
            dice, hero, [{"name": "Wolf", "threat": "standard", "count": 2}], [ally]
        )
        assert any(c.controlled == "ai" for c in fight.combatants)
        while fight.status == "active":
            assert fight.current.id == "pc"
            cmb.player_action(dice, fight, "attack")
        assert fight.status in ("victory", "defeat")


# ---- saves and rewind -----------------------------------------------------------------


def test_save_and_load_a_game(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    dm.turns.append(quiet_turn("You find a quiet inn."))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I look for an inn"})
    made = client.post(f"/api/worlds/{wid}/saves", json={"name": "  At the   inn "})
    assert made.status_code == 201, made.text
    slot = made.json()
    assert slot["name"] == "At the inn" and slot["kind"] == "manual"
    assert slot["character"]["name"] == "Ysolde" and slot["day"] == 1
    assert "quiet inn" in slot["scene"]

    dm.turns.append(quiet_turn("You burn the inn down."))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I burn it"})
    from app.play import clock

    clock.advance(client.app.state.app.worlds.open(wid), clock.REAL_SECONDS_PER_DAY)
    assert client.get(f"/api/worlds/{wid}/play").json()["clock"]["day"] == 2

    done = client.post(f"/api/worlds/{wid}/saves/{slot['id']}/load")
    assert done.status_code == 200, done.text
    state = done.json()["state"]
    assert state["clock"]["day"] == 1
    assert state["messages"][-1]["text"] == "You find a quiet inn."
    # Loading autosaved the present first, so the load itself can be undone.
    names = [s["name"] for s in done.json()["saves"]]
    assert names[0] == "Before loading “At the inn”"
    back = client.post(f"/api/worlds/{wid}/saves/{done.json()['saves'][0]['id']}/load")
    assert back.json()["state"]["clock"]["day"] == 2

    # Rename and delete.
    renamed = client.patch(
        f"/api/worlds/{wid}/saves/{slot['id']}", json={"name": "Inn"}
    ).json()
    assert renamed["name"] == "Inn"
    assert client.delete(f"/api/worlds/{wid}/saves/{slot['id']}").status_code == 204
    assert slot["id"] not in [
        s["id"] for s in client.get(f"/api/worlds/{wid}/saves").json()
    ]
    assert client.post(f"/api/worlds/{wid}/saves/{slot['id']}/load").status_code == 400


def test_rewind_to_before_an_action(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    for text in ("I open the door", "I step inside", "I pull the lever"):
        dm.turns.append(quiet_turn(f"You do it: {text}."))
        client.post(f"/api/worlds/{wid}/play/act", json={"text": text})
    autos = [
        s for s in client.get(f"/api/worlds/{wid}/saves").json() if s["kind"] == "auto"
    ]
    assert [s["name"] for s in autos] == [
        "“I pull the lever”",
        "“I step inside”",
        "“I open the door”",
    ]
    state = client.post(f"/api/worlds/{wid}/saves/{autos[1]['id']}/load").json()[
        "state"
    ]
    texts = [m["text"] for m in state["messages"]]
    assert "You do it: I open the door." in texts
    assert not any("step inside" in t for t in texts)
    # Each new action adds one autosave; a refused action twice in a row adds just one.
    before = len(client.get(f"/api/worlds/{wid}/saves").json())
    dm.turns.append(quiet_turn("Again."))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I try again"})
    assert len(client.get(f"/api/worlds/{wid}/saves").json()) == before + 1
    for _ in range(2):  # no check is waiting, so the roll is refused
        assert client.post(f"/api/worlds/{wid}/play/roll").status_code == 400
    assert len(client.get(f"/api/worlds/{wid}/saves").json()) == before + 2


def test_autosaves_are_capped(game, monkeypatch):
    from app.play import saves

    monkeypatch.setattr(saves, "MAX_AUTO", 3)
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    for i in range(5):
        dm.turns.append(quiet_turn(f"Step {i}."))
        client.post(f"/api/worlds/{wid}/play/act", json={"text": f"Step {i}"})
    listed = client.get(f"/api/worlds/{wid}/saves").json()
    assert len(listed) == 3
    folder = app_saves_dir(client, wid)
    assert len(list(folder.glob("*.db"))) == 3


def app_saves_dir(client, wid):
    return client.app.state.app.worlds.path_for(wid).parent / "saves"


# ---- the game takes over the numbers (from the real-run report) ------------------------


def test_dm_only_needs_a_check_when_it_asks_for_one():
    turn = quiet_turn("Wolves!", start_combat=True)
    del turn["check"]
    assert DMTurn.model_validate(turn).check is None
    asks = quiet_turn("A ledge.", needs_check=True)
    del asks["check"]
    with pytest.raises(ValueError):
        DMTurn.model_validate(asks)
    # A check sent alongside needs_check false is dropped, not acted on.
    assert DMTurn.model_validate(quiet_turn("Calm.")).check is None


def far_hex(client, wid):
    m = client.get(f"/api/worlds/{wid}/map").json()
    here = m["party"]["hex"]
    land = {
        (h["col"], h["row"])
        for h in m["hexes"]
        if h["terrain"] not in ("ocean", "shallows")
    }
    return max(
        (tuple(h) for h in m["revealed"] if tuple(h) in land and list(h) != here),
        key=lambda h: abs(h[0] - here[0]) + abs(h[1] - here[1]),
    )


def test_ambush_foes_come_from_the_region_and_the_game_sets_numbers(game, monkeypatch):
    from app.play import session

    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = client.app.state.app.worlds.open(wid)
    # Tough enough to see their first turn whatever the foes roll first.
    hero = store.get_character(pc["id"])
    hero["hp"] = hero["max_hp"] = 200
    store.put_character(hero["name"], {k: v for k, v in hero.items() if k not in ("id", "owner", "name", "created_at")}, owner=hero["owner"], character_id=hero["id"])

    def ambush(rng, terrain, route, danger):
        h = route.path[1]
        return {
            "day": 1,
            "index": 1,
            "hex": list(h),
            "region_id": terrain.cells[h]["region_id"],
            "danger": 3,
        }

    monkeypatch.setattr(session, "roll_encounter", ambush)
    seen = []
    real = dm.generate_json

    async def spy(role, schema, messages, *, temperature=None):
        seen.append(schema.__name__)
        if schema.__name__ == "Scene":
            seen.append(messages[-1]["content"])
        return await real(role, schema, messages, temperature=temperature)

    dm.generate_json = spy
    state = client.post(
        f"/api/worlds/{wid}/play/travel", json={"hex": list(far_hex(client, wid))}
    ).json()
    # No full DM turn was asked for: just a short scene.
    assert "Scene" in seen and "DMTurn" not in seen and "PartyTurn" not in seen
    regions = {e["id"]: e for e in store.list_entities("region")}
    foe_names = {f["name"] for r in regions.values() for f in r["data"]["foes"]}
    combat_start = next(m for m in state["messages"] if m["kind"] == "combat")
    assert state["combat"], "the hero should still be standing at their first turn"
    enemies = [c for c in state["combat"]["combatants"] if c["side"] == "enemy"]
    assert enemies
    if enemies:
        assert all(any(c["name"].startswith(n) for n in foe_names) for c in enemies)
        # The DM was told exactly who attacks.
        task = next(
            s for s in seen if isinstance(s, str) and "attacked by exactly" in s
        )
        assert enemies[0]["name"].rstrip(" 0123456789") in task
    assert combat_start["data"]["event"] == "start"


def test_loot_and_rewards_stand_even_if_the_dm_fails(game):
    from app.llm.client import LLMError
    from app.play import session

    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    boss = {"name": "Ogre chief", "threat": "boss", "count": 1, "description": "Big",
            "attack_name": "a great maul", "ranged": False}  # fmt: skip
    fight = cmb.start_combat(
        Dice(random.Random(2)), sheet(level=41, hp=200, max_hp=200), [boss]
    )
    for s in range(10):  # a boss always drops gear or a scroll, never plain
        loot = session.ordinary_loot(Dice(random.Random(s)), fight, 41, "pc:x")
        drops = [i for i in loot if i["kind"] in ("weapon", "armor", "shield", "cape", "ring", "amulet", "scroll")]
        assert len(drops) == 1 and drops[0]["rarity"] != "common"
        assert drops[0].get("level", 41) == 41
    bandit = dict(boss, name="Bandit", threat="elite", attack_name="a rusty sabre")
    fight = cmb.start_combat(
        Dice(random.Random(2)), sheet(level=41, hp=200, max_hp=200), [bandit]
    )
    found = [session.ordinary_loot(Dice(random.Random(s)), fight, 41) for s in range(40)]
    assert any(i["base"] == "shortsword" and "Bandit" in i["name"] for f in found for i in f)

    # Win a fight while the DM is down: XP and gold still land.
    real = dm.generate_json

    async def broken(role, schema, messages, *, temperature=None):
        if schema.__name__ in ("Aftermath", "PartyAftermath"):
            raise LLMError("LM Studio closed")
        return await real(role, schema, messages, temperature=temperature)

    dm.generate_json = broken
    enemy = {"name": "Rat", "threat": "minion", "count": 1, "description": "",
             "attack_name": "teeth", "ranged": False}  # fmt: skip
    dm.turns.append(quiet_turn("A rat!", start_combat=True, enemies=[enemy]))
    state = client.post(
        f"/api/worlds/{wid}/play/act", json={"text": "I poke the rat"}
    ).json()
    for _ in range(60):
        if state["play"]["mode"] == "explore":
            break
        target = next(
            c["id"]
            for c in state["combat"]["combatants"]
            if c["side"] == "enemy" and c["alive"]
        )
        state = client.post(
            f"/api/worlds/{wid}/play/combat",
            json={"action": "attack", "target_id": target},
        ).json()
    end = next(
        m for m in reversed(state["messages"]) if m["data"].get("event") == "end"
    )
    if end["data"]["status"] == "victory":
        assert state["character"]["xp"] == 25 and "gold" in end["text"]


def test_live_narration_and_warmup_endpoints(game):
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    assert client.get(f"/api/worlds/{wid}/play/live?after=1").json() == {"writing": False, "text": "", "messages": []}
    assert client.post("/api/llm/warm?role=dm").json()["status"] == "ready"
