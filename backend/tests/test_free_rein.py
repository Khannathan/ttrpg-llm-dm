"""Free rein: the world model writes the world's rulebook, the game checks and simulates
it, the model revises, and the standard numbers stand in when it can't get there."""

from typing import Any

from app.llm.fake import FakeLLMService
from app.play.cards import catalog as cat
from app.play.cards import foes as foe_
from app.rules import rulebook as rb
from app.rules import sim
from app.storage.world_store import WorldRegistry
from app.worldgen import freerein
from app.worldgen import schemas as sc
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings


def _draft(**changes: float) -> dict[str, Any]:
    numbers = {**rb.DEFAULTS, **changes}
    return {"idea": "Grim and quick.", "numbers": [{"key": k, "value": v} for k, v in numbers.items()]}


BAD = _draft(**{"foes.minion.hit": 9, "foes.standard.hit": 14, "foes.elite.hit": 22, "foes.boss.hit": 30})
GOOD = _draft(**{"foes.standard.hit": 8, "foes.standard.hp": 20, "price.heal": 1.8})


class Scripted(FakeLLMService):
    """The stand-in model, but with set answers for the rulebook and the second opinion."""

    def __init__(self, books: list[dict[str, Any]], opinion: dict[str, Any] | None = None):
        super().__init__(seed=4)
        self.books = list(books)
        self.opinion = opinion
        self.asked = 0

    async def generate_json(self, role, schema, messages, **kw):
        if schema is sc.Rulebook:
            self.asked += 1
            return schema.model_validate(self.books.pop(0) if len(self.books) > 1 else self.books[0])
        if schema is sc.SecondOpinion and self.opinion is not None:
            return schema.model_validate(self.opinion)
        return await super().generate_json(role, schema, messages, **kw)


def test_a_rulebook_changes_the_games_numbers_only_while_active():
    book = {"numbers": {**rb.DEFAULTS, "cards.budget.1": 8.0, "foes.boss.hp": 200}}
    base_budget = cat.budget(1)
    with rb.use(book):
        assert cat.budget(1) == 8.0 and foe_.FOE_STATS["boss"]["hp"] == 200
        assert cat.PRICE["guard"] == rb.DEFAULTS["price.guard"]
    assert cat.budget(1) == base_budget and foe_.FOE_STATS["boss"]["hp"] == 130


def test_check_keeps_numbers_in_bounds_and_in_order():
    numbers, notes, fell = rb.check({**rb.DEFAULTS, "price.guard": 99, "foes.elite.hp": 10})
    assert numbers["price.guard"] == rb.DEFAULTS["price.guard"] and "price.guard" in fell
    assert numbers["foes.elite.hp"] == rb.DEFAULTS["foes.elite.hp"]
    numbers, _, fell = rb.check({**rb.DEFAULTS, "foes.elite.hp": 140, "foes.boss.hp": 120})
    assert numbers["foes.boss.hp"] == 130 and "foes.elite.hp" in fell  # the whole row falls back
    assert sim.judge({"numbers": rb.DEFAULTS})["ok"]
    assert not sim.judge({"numbers": rb.check(_bad := {n["key"]: n["value"] for n in BAD["numbers"]})[0]})["ok"]


async def _world(data_dir, llm, **kw):
    registry = WorldRegistry(data_dir / "worlds")
    wid, store = registry.create("fr")
    s = WorldSettings(prompt="a grim marsh of drowned kings", seed=3, addons=["free_rein"], **kw)
    await WorldGenerator(llm, store, s).run()
    return registry, wid, store


async def test_the_model_revises_until_the_simulator_is_happy(isolated_data_dir):
    llm = Scripted([BAD, GOOD])
    registry, wid, store = await _world(isolated_data_dir, llm)
    book = store.get_world_meta("rulebook")
    assert llm.asked == 2 and book["source"] == "ai" and book["rounds"] == 1
    assert book["numbers"]["foes.standard.hit"] == 8
    assert any(e["title"] == "Balance report" for e in store.list_lore())
    rb.activate(None)
    registry.open(wid)  # opening the world makes its rulebook the active one
    assert foe_.FOE_STATS["standard"]["hit"] == 8
    rb.activate(None)


async def test_still_failing_falls_back_to_the_standard_numbers_and_says_so(isolated_data_dir):
    llm = Scripted([BAD])
    _, _, store = await _world(isolated_data_dir, llm)
    book = store.get_world_meta("rulebook")
    assert llm.asked == 1 + freerein.REVISIONS and book["source"] == "standard"
    assert book["numbers"] == rb.DEFAULTS and book["failures"]
    report = next(e for e in store.list_lore() if e["title"] == "Balance report")
    assert "standard numbers" in report["body"]
    rb.activate(None)


async def test_second_opinion_changes_are_kept_only_if_they_pass(isolated_data_dir):
    nice = {"verdict": "adjust", "notes": "Healing is a touch dear.", "numbers": [{"key": "price.heal", "value": 1.6}]}
    _, _, store = await _world(isolated_data_dir, Scripted([GOOD], nice), second_opinion=True)
    book = store.get_world_meta("rulebook")
    assert book["opinion"]["kept"] and book["numbers"]["price.heal"] == 1.6
    rb.activate(None)
    wild = {"verdict": "adjust", "notes": "Hit harder.", "numbers": [{"key": "foes.standard.hit", "value": 14},
            {"key": "foes.elite.hit", "value": 22}, {"key": "foes.boss.hit", "value": 30}, {"key": "foes.minion.hit", "value": 9}]}  # fmt: skip
    _, _, store = await _world(isolated_data_dir / "b", Scripted([GOOD], wild), second_opinion=True)
    book = store.get_world_meta("rulebook")
    assert not book["opinion"]["kept"] and book["numbers"]["foes.standard.hit"] == 8
    rb.activate(None)


async def test_worlds_without_free_rein_have_no_rulebook(isolated_data_dir):
    registry = WorldRegistry(isolated_data_dir / "worlds")
    _, store = registry.create("plain")
    await WorldGenerator(FakeLLMService(seed=4), store, WorldSettings(prompt="a quiet valley", seed=3)).run()
    assert store.get_world_meta("rulebook") is None and store.get_meta("gen:rulebook") is None


# ---- stage 7: peoples and classes -------------------------------------------------------------


def _peoples(store, die: int = 8, scale: float = 1.0, bonus: int = 2) -> dict[str, Any]:
    classes = store.get_meta("gen:classes")["classes"]
    races = store.get_meta("gen:races")["races"]
    return {
        "classes": [{"name": c["name"], "hit_die": die, "armor_training": "medium", "saving_throws": ["CON", "WIS"],
                     "primary_abilities": [c["key_ability"]], "pool_scale": scale} for c in classes],
        "races": [{"name": r["name"], "ability_bonuses": [{"ability": "CON", "bonus": bonus}], "speed": 33} for r in races],
    }  # fmt: skip


class People(Scripted):
    def __init__(self, make):
        super().__init__([GOOD])
        self.make = make
        self.peoples_asked = 0

    async def generate_json(self, role, schema, messages, **kw):
        if schema is sc.PeoplesNumbers:
            self.peoples_asked += 1
            return schema.model_validate(self.make(self.peoples_asked))
        return await super().generate_json(role, schema, messages, **kw)


async def test_classes_and_peoples_get_the_worlds_own_numbers(isolated_data_dir):
    from app.worldgen import fr_peoples

    holder: dict[str, Any] = {}
    llm = People(lambda n: _peoples(holder["store"], die=10, scale=1.2))
    registry = WorldRegistry(isolated_data_dir / "worlds")
    _, store = registry.create("p")
    holder["store"] = store
    s = WorldSettings(prompt="a grim marsh of drowned kings", seed=3, addons=["free_rein"])
    await WorldGenerator(llm, store, s).run()
    book = store.get_world_meta(fr_peoples.META)
    assert llm.peoples_asked >= 1
    kept = [k for k in store.list_entities("class") if k["name"] in book["classes"]]
    assert kept and all(k["data"]["hit_die"] == 10 and k["data"]["pool_scale"] == 1.2 for k in kept)
    race = store.list_entities("race")[0]
    assert race["data"]["speed"] == 35 and race["data"]["ability_bonuses"] == [{"ability": "CON", "bonus": 2}]
    report = next(e for e in store.list_lore() if e["title"] == "Balance report")
    assert "Peoples and classes" in report["body"]


def test_class_and_people_checks():
    from app.worldgen import fr_peoples as fp

    k = {"name": "Mire Knight", "role": "martial", "key_ability": "STR"}
    nums, notes = fp.check_class({"hit_die": 9, "armor_training": "heavy", "saving_throws": ["CON", "CON"],
                                  "primary_abilities": ["CON"], "pool_scale": 3}, k)  # fmt: skip
    assert nums is None  # only one different save
    nums, notes = fp.check_class({"hit_die": 9, "armor_training": "heavy", "saving_throws": ["CON", "STR"],
                                  "primary_abilities": ["CON"], "pool_scale": 3}, k)  # fmt: skip
    assert nums["hit_die"] in (8, 10) and nums["pool_scale"] == 1.0 and nums["primary_abilities"][0] == "STR"
    assert fp.check_race({"ability_bonuses": [{"ability": "STR", "bonus": 3}, {"ability": "DEX", "bonus": 3}]}, "X")[0] is None
    r, _ = fp.check_race({"ability_bonuses": [{"ability": "STR", "bonus": 3}, {"ability": "INT", "bonus": -2}], "speed": 41}, "X")
    assert r["speed"] == 40 and len(r["ability_bonuses"]) == 2
    # A class far weaker than the targets is caught by the simulator.
    weak = fp.judge_classes({"Glass": {"hit_die": 4, "armor_training": "none", "saving_throws": ["INT", "WIS"],
                                       "primary_abilities": ["STR"], "pool_scale": 0.5}}, {"Glass": "martial"})  # fmt: skip
    ok = fp.judge_classes({"Iron": {"hit_die": 10, "armor_training": "heavy", "saving_throws": ["CON", "STR"],
                                    "primary_abilities": ["STR"], "pool_scale": 1.0}}, {"Iron": "martial"})  # fmt: skip
    assert not ok["failures"]
    assert weak["wins"]["Glass"] <= ok["wins"]["Iron"]
