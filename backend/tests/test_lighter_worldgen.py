"""Lighter world building: townsfolk written on the first visit, short class features, and
names made by code in each people's style."""

import random

from conftest import as_hero

from app.worldgen import names as nm
from app.worldgen import people as ppl
from app.worldgen.schemas import CharClass
from tests.test_play import game  # noqa: F401  (the fixture)


def test_names_follow_the_samples_and_dont_repeat():
    namer = nm.Namer(["Thorvak", "Brenna Holt", "Ulrika", "Dagmar"])
    made = namer.make(random.Random(3), 12)
    assert len(made) == 12 and len({m.lower() for m in made}) == 12
    firsts = [m.split()[0] for m in made]
    assert not {"thorvak", "brenna", "ulrika", "dagmar"} & {f.lower() for f in firsts}
    starts = {s for s in ("Tho", "Bre", "U", "Da")}
    assert all(any(f.startswith(s) for s in starts) for f in firsts)
    assert nm.syllables("aelith") == ["ae", "lith"]
    assert nm.Namer([]).make(random.Random(1), 3)  # no samples: a plain fallback


def test_class_features_are_kept_short():
    data = {"name": "Tidecaller", "description": "d", "role": "caster", "key_ability": "WIS", "uses_magic": True,
            "magic_source": "the tides", "features": [{"name": f"F{i}", "description": "x"} for i in range(4)]}  # fmt: skip
    assert len(CharClass.model_validate(data).features) == 3
    field = CharClass.model_fields["features"]
    assert "2-3" in field.description


def test_only_the_starting_town_is_peopled_at_creation(game):  # noqa: F811
    client, wid, pc, _ = game
    store = client.app.state.app.worlds.open(wid)
    start = store.get_meta("opening")["starting_settlement_id"]
    towns = store.list_entities("settlement")
    assert not store.get_entity(start)["data"].get("npcs_pending")
    assert all(t["data"].get("npcs_pending") for t in towns if t["id"] != start)
    people = [n for n in store.list_entities("npc") if not n["data"].get("stub")]
    assert people and all(n["data"]["settlement_id"] == start for n in people)
    assert all(r["data"].get("sample_names") for r in store.list_entities("race"))


def test_a_town_gets_its_people_once(game):  # noqa: F811
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    store = client.app.state.app.worlds.open(wid)
    llm = client.app.state.app.llm
    town = next(t for t in store.list_entities("settlement") if t["data"].get("npcs_pending"))
    made = client.portal.call(ppl.populate, llm, store, town["id"])
    assert made and not store.get_entity(town["id"])["data"].get("npcs_pending")
    locals_ = [n for n in store.list_entities("npc") if n["data"].get("settlement_id") == town["id"]]
    assert {n["name"] for n in locals_} >= set(made)
    assert all(n["data"].get("race_id") for n in locals_)
    assert client.portal.call(ppl.populate, llm, store, town["id"]) == []  # done already


def test_a_failed_call_leaves_the_town_for_later(game):  # noqa: F811
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    store = client.app.state.app.worlds.open(wid)
    town = next(t for t in store.list_entities("settlement") if t["data"].get("npcs_pending"))

    class Broken:
        async def generate_json(self, *a, **k):
            raise RuntimeError("model gone")

    assert client.portal.call(ppl.ensure, Broken(), store, town["id"]) == []
    assert store.get_entity(town["id"])["data"].get("npcs_pending")


def test_the_prompt_offers_names_to_pick(game):  # noqa: F811
    client, wid, pc, _ = game
    store = client.app.state.app.worlds.open(wid)
    llm = client.app.state.app.llm
    seen = []
    real = llm.generate_json

    async def spy(role, schema, messages, **kw):
        seen.append((role, messages[-1]["content"]))
        return await real(role, schema, messages, **kw)

    llm.generate_json = spy
    town = next(t for t in store.list_entities("settlement") if t["data"].get("npcs_pending"))
    client.portal.call(ppl.populate, llm, store, town["id"])
    role, prompt = seen[0]
    assert role == "dm"  # the model already loaded for play, not the world builder
    assert "Name each one from this list" in prompt and town["name"] in prompt


def test_a_leader_known_only_by_name_is_written_in_full_with_their_town(game):  # noqa: F811
    # 2026-12-13: Exarch Valerius Quint stayed "The High Refiner" with no people or manner.
    from app.worldgen.schemas import NPCList

    client, wid, pc, _ = game
    store = client.app.state.app.worlds.open(wid)
    town = next(t for t in store.list_entities("settlement") if t["data"].get("npcs_pending"))
    race = store.list_entities("race")[0]
    sid = store.put_entity("npc", "Exarch Quill", {"name": "Exarch Quill", "race": "", "race_id": "", "occupation": "The High Refiner",
                                                   "settlement_id": town["id"], "personality": "", "appearance": "", "stub": True})  # fmt: skip
    seen = []

    class Model:
        async def generate_json(self, role, schema, messages, **kw):
            seen.append(messages[-1]["content"])
            entry = {"race": race["name"], "occupation": "refiner", "settlement": town["name"], "alignment": "true neutral",
                     "personality": "Cold and exact.", "appearance": "Gold-threaded robes.", "wants": "w", "secret": "s"}  # fmt: skip
            return NPCList.model_validate({"npcs": [{**entry, "name": "Exarch Quill"}, {**entry, "name": "Mira Fen"}]})

    made = client.portal.call(ppl.populate, Model(), store, town["id"])
    assert "Exarch Quill" in seen[0] and made == ["Mira Fen"]
    data = store.get_entity(sid)["data"]
    assert data["personality"] == "Cold and exact." and data["occupation"] == "The High Refiner"
    assert data["race_id"] == race["id"] and not data.get("stub")
