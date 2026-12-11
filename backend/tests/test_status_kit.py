"""The status kit (app/play/cards/statuses.py) and the world setting "Invented statuses"."""

import random

from app.llm.fake import FakeLLMService
from app.play.cards import catalog as cat
from app.play.cards import engine as eng
from app.play.cards import statuses as st
from app.storage.world_store import WorldRegistry
from app.worldgen import statuses as wst
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings

ROT = {
    "name": "Rotblight", "word": "rotting", "like": "poisoned", "flavor": "Grey mould creeps under the skin.",
    "tags": ["rot", "curse"], "stacking": "add", "fades": {"how": "one", "when": "start"}, "linger": "none",
    "parts": [{"part": "hurt", "when": "start"}, {"part": "weaker", "pct": 10}],
}  # fmt: skip


def test_the_games_own_statuses_are_built_from_the_kit():
    for k, d in st.BASE.items():
        if d.get("engine"):  # run by the engine itself (Reckoning), not by kit parts
            continue
        assert d["parts"] and all(p["part"] in st.PARTS for p in d["parts"])
        assert st.STATUSES[k]
    # The kit's price formula lands near the tuned prices of the game's own.
    for k in ("poisoned", "frightened", "blinded", "prone", "stunned", "might"):
        free = {**st.BASE[k], "id": "x"}
        assert 0.6 <= st.price(free) / st.BASE[k]["price"] <= 1.4, k


def test_check_keeps_an_invented_status_inside_the_kit():
    d, notes = st.check(ROT)
    assert d and d["id"] == "rotblight" and d["kind"] == "debuff" and "debuff" in d["tags"]
    assert "Loses HP equal to its stacks" in d["text"] and "10% less" in d["text"]
    wild = {**ROT, "name": "Doom", "parts": [{"part": "lose_turn"}, {"part": "teleport"}, {"part": "weaker", "pct": 400}]}
    d, notes = st.check(wild)
    assert d and [p["part"] for p in d["parts"]] == ["weaker"] and d["parts"][0]["pct"] == 50
    assert any("teleport" in n for n in notes) and any("Stunned" in n for n in notes)
    assert st.check({**ROT, "name": "Nothing", "parts": [{"part": "checks", "n": -2}]})[0] is None
    assert st.check({**ROT, "like": "dancing"})[0] is None
    assert st.check({**ROT, "name": "Poisoned"})[0] is None  # the game's own name
    heavy = {**ROT, "name": "Doomrot", "fades": {"how": "never", "when": "end"},
             "parts": [{"part": "weaker", "pct": 50}, {"part": "fewer_cards", "n": 2}, {"part": "exposed", "pct": 50}]}  # fmt: skip
    assert st.check(heavy)[0] is None  # too strong for a stand-in for poison


def test_a_buff_cannot_carry_harm_and_checks_linger():
    d, _ = st.check({"name": "Saint's Grace", "like": "might", "parts": [{"part": "hurt"}, {"part": "stronger"},
                     {"part": "checks", "n": -3}], "fades": {"how": "never", "when": "end"}, "tags": ["holy"]})  # fmt: skip
    assert [p["part"] for p in d["parts"]] == ["stronger", "checks"] and d["parts"][1]["n"] == 3
    assert d["linger"] == "long" and d["kind"] == "buff"


def test_nobody_loses_two_turns_in_a_row():
    defs = st.as_defs([st.check({**ROT, "name": "Mindfog", "like": "stunned", "parts": [{"part": "lose_turn"}]})[0]])
    s: dict = {}
    assert st.add(s, "mindfog", 1, defs)
    tick = st.start_of_turn(s, defs)
    assert tick["skip"] == "mindfog" and "mindfog" not in s
    assert not st.add(s, "stunned", 1, defs) and not st.add(s, "mindfog", 1, defs)  # steady
    st.end_of_turn(s, defs)
    assert not st.add(s, "stunned", 1, defs)  # still steady through the next turn
    st.start_of_turn(s, defs)
    st.end_of_turn(s, defs)
    assert st.add(s, "stunned", 1, defs)


def test_cleanse_by_tag():
    defs = st.as_defs([st.check(ROT)[0]])
    s = {"rotblight": 2, "burning": 3, "might": 2}
    assert st.cleanse(s, "curse", defs) == ["rotblight"] and "burning" in s
    assert set(st.cleanse(s, "debuff", defs)) == {"burning"} and s == {"might": 2}


def test_invented_statuses_stand_in_for_the_games_own_in_a_fight():
    rot = st.check(ROT)[0]
    venom = cat.card("t:v", "Venom", "spell", 1, "foe", [{"do": "status", "status": "poisoned", "stacks": 3}])
    hero = eng.hero("Ash", 60, 60, [venom] * 12)
    rng = random.Random(3)
    b = eng.start_battle(rng, [hero], [{"name": "Rat", "threat": "standard"}], status_defs=[rot])
    h = eng.get(b, "pc")
    card = h["hand"][0]
    assert card["effects"][0]["status"] == "rotblight" and "Rotblight" in cat.card_text(card)
    f = eng.foes(b)[0]
    eng.play_card(b, rng, "pc", card["uid"], f["id"])
    assert f["statuses"].get("rotblight")
    view = eng.view(b, "pc")
    shown = [s for x in view["fighters"] for s in x["statuses"]]
    assert any(s["name"] == "Rotblight" and "Loses HP" in s["text"] for s in shown)
    assert "status_defs" not in view


def test_lingering_statuses_affect_checks_until_rest():
    d = st.check({**ROT, "name": "Deep Wound", "like": "restrained", "linger": "short",
                  "parts": [{"part": "exposed", "pct": 20}, {"part": "checks", "n": -2}]})[0]  # fmt: skip
    sheet = {"lingering": st.lingering({"deep_wound": 1}, st.as_defs([d]))}
    assert st.check_bonus(sheet) == -2
    assert st.rest(sheet, long=False) == ["deep_wound"] and st.check_bonus(sheet) == 0


async def test_worlds_invent_statuses_unless_the_setting_is_off(isolated_data_dir):
    registry = WorldRegistry(isolated_data_dir / "worlds")
    _, store = registry.create("a")
    await WorldGenerator(FakeLLMService(seed=4), store, WorldSettings(prompt="a drowned empire", seed=3)).run()
    gen = store.get_meta("gen:statuses")
    assert gen is not None
    kept = wst.of(store)
    assert all(d["like"] in st.LIKES and d["text"] for d in kept)
    if kept:
        assert any(e["category"] == "status" for e in store.list_lore())
    _, off = registry.create("b")
    s = WorldSettings(prompt="a drowned empire", seed=3, invented_statuses=False)
    await WorldGenerator(FakeLLMService(seed=4), off, s).run()
    assert off.get_meta("gen:statuses") is None and wst.of(off) == []
