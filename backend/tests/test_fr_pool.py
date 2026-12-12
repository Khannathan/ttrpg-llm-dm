"""Stage 7: a free rein class composes its own cards from the block library."""

from __future__ import annotations

import random
from typing import Any

from app.characters import card_names
from app.characters import fr_pool as fp
from app.llm.fake import FakeLLMService
from app.play.cards import catalog as cat
from app.play.cards import decks
from app.play.cards import rewards as rw
from app.rules import sim
from app.storage.world_store import WorldRegistry

GID = "heat"
GOOD = [
    {"name": "Searing Cut", "type": "attack", "cost": 1, "target": "foe", "rarity": "common",
     "parts": [{"part": "damage", "share": 0.8}, {"part": "heat", "share": 0.3}]},
    {"name": "Ember Wall", "type": "guard", "cost": 1, "target": "self", "rarity": "common", "parts": [{"part": "guard", "share": 1}]},
    {"name": "Blaze", "type": "spell", "cost": 2, "target": "row", "rarity": "uncommon",
     "parts": [{"part": "damage", "share": 0.7}, {"part": "status:burning", "share": 0.3}]},
    {"name": "Stoke", "type": "technique", "cost": 0, "target": "self", "rarity": "common", "parts": [{"part": "vent", "share": 1}]},
    {"name": "Inferno", "type": "spell", "cost": 3, "target": "all_foes", "rarity": "rare", "parts": [{"part": "damage", "share": 1}]},
    {"name": "Cinder Guard", "type": "guard", "cost": 2, "target": "self", "rarity": "uncommon",
     "parts": [{"part": "guard", "share": 0.7}, {"part": "draw", "share": 0.3}]},
    {"name": "Flare", "type": "attack", "cost": 1, "target": "foe", "rarity": "common", "parts": [{"part": "damage", "share": 1}]},
    {"name": "Ash Mend", "type": "spell", "cost": 1, "target": "self", "rarity": "common", "parts": [{"part": "heal", "share": 1}]},
]  # fmt: skip
BAD = [{**GOOD[0], "parts": [{"part": "made-up", "share": 1}]}, *GOOD[1:]]


class Pool(FakeLLMService):
    def __init__(self, answers: list[list[dict[str, Any]]]):
        super().__init__(seed=2)
        self.answers = list(answers)
        self.asked: list[list[dict[str, str]]] = []

    async def generate_json(self, role, schema, messages, **kw):
        if schema is fp.ClassPool:
            self.asked.append(list(messages))
            return schema.model_validate({"cards": self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]})
        return await super().generate_json(role, schema, messages, **kw)


def _store(tmp):
    _, store = WorldRegistry(tmp / "worlds").create("p")
    store.set_meta("settings", {"addons": ["free_rein"]})
    cid = store.put_entity("class", "Pyre Knight", {"role": "martial", "key_ability": "STR", "hit_die": 10, "gimmick": GID,
                                                     "description": "Burns its foes.", "features": []})  # fmt: skip
    return store, cid


def test_the_prompt_lists_the_gimmicks_own_parts():
    task = fp._task({"name": "Pyre Knight", "data": {"gimmick": GID}}, GID)
    assert "- heat:" in task and "- vent:" in task and "- damage:" in task


def test_a_card_off_the_menu_goes_back_with_the_reason():
    assert fp.check_card("martial", GID, fp._plain(GOOD[0])) == []
    why = fp.check_card("martial", GID, fp._plain(BAD[0]))
    assert why and "made-up" in why[0]


async def test_the_model_revises_until_every_card_fits(isolated_data_dir):
    store, cid = _store(isolated_data_dir)
    llm = Pool([BAD, GOOD])
    pool = await fp.ensure(llm, store, cid)
    assert len(llm.asked) == 2 and "made-up" in llm.asked[1][-1]["content"]
    assert [c["name"] for c in pool] == [c["name"] for c in GOOD]
    data = store.get_entity(cid)["data"]
    assert data["card_pool_report"]["rounds"] == 1 and not data["card_pool_report"]["standard"]
    assert any(e["title"] == "Class cards: Pyre Knight" for e in store.list_lore())
    await fp.ensure(llm, store, cid)  # asked once only
    assert len(llm.asked) == 2


async def test_cards_still_off_the_menu_are_left_out(isolated_data_dir):
    store, cid = _store(isolated_data_dir)
    pool = await fp.ensure(Pool([BAD]), store, cid)
    assert "Searing Cut" not in [c["name"] for c in pool] and len(pool) == len(GOOD) - 1
    assert store.get_entity(cid)["data"]["card_pool_report"]["rounds"] == fp.REVISIONS


async def test_a_pool_that_misses_the_fun_targets_falls_back_and_says_so(isolated_data_dir, monkeypatch):
    store, cid = _store(isolated_data_dir)
    monkeypatch.setattr(fp, "judge", lambda *a, **k: ["the class wins only 10% of ordinary fights at rank 1"])
    pool = await fp.ensure(Pool([GOOD]), store, cid)
    assert pool == [] and store.get_entity(cid)["data"]["card_pool_report"]["standard"]
    page = next(e for e in store.list_lore() if e["title"] == "Class cards: Pyre Knight")
    assert "game's own cards" in page["body"]


async def test_a_model_that_cant_answer_leaves_the_games_cards(isolated_data_dir):
    store, cid = _store(isolated_data_dir)

    class Broken(FakeLLMService):
        async def generate_json(self, role, schema, messages, **kw):
            if schema is fp.ClassPool:
                raise RuntimeError("down")
            return await super().generate_json(role, schema, messages, **kw)

    assert await fp.ensure(Broken(seed=1), store, cid) == []
    assert store.get_entity(cid)["data"]["card_pool"] == []


def test_the_pool_plays_in_the_simulator():
    r = sim.fights("martial", 3, n=6, encounters=sim.ORDINARY, gimmick=GID, cards=[fp._plain(c) for c in GOOD])
    assert r["win"] > 0


def _hero(pool: list[dict[str, Any]] | None, gimmick: str = GID) -> dict[str, Any]:
    s = sim.hero("martial", 3, gimmick=gimmick)
    s["class"].update(gimmick=GID, card_pool=pool or [])
    decks.record(s)
    return s


def test_rewards_offer_the_class_pool_on_the_curve():
    s = _hero([fp._plain(c) for c in GOOD])
    seen = set()
    for i in range(40):
        for c in rw.offer(s, "region_boss", random.Random(i))["cards"]:
            seen.add(c["key"])
            assert not cat.check(c, int(s["level"])), c
    assert any(k.startswith("pool:") for k in seen) and any(not k.startswith("pool:") for k in seen)
    lib = rw.library(s)
    assert sum(c["group"] == "class" for c in lib["cards"]) == len(GOOD)


def test_a_hero_on_another_gimmick_isnt_offered_the_pool():
    s = _hero([fp._plain(c) for c in GOOD], gimmick="flow")
    assert rw.class_pool(s) == []
    for i in range(10):
        assert not any(c["key"].startswith("pool:") for c in rw.offer(s, "quest", random.Random(i))["cards"])


async def test_the_sheet_carries_the_pool(isolated_data_dir):
    store, cid = _store(isolated_data_dir)
    await fp.ensure(Pool([GOOD]), store, cid)
    sheet = {"class": {"id": cid, "name": "Pyre Knight"}}
    card_names.sync(store, sheet)
    assert len(sheet["class"]["card_pool"]) == len(GOOD)
