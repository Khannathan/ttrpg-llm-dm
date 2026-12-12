"""World tables (adventure state, quests, standings, parties) and the chronicle."""

from app.play import chronicle as chron
from app.play import quests as qst
from app.storage.world_store import ADVENTURE, HERO
from tests.test_play import game  # noqa: F401  (the fixture)


def test_each_adventure_keeps_its_own_rows(tmp_path):
    from app.storage.world_store import WorldStore

    store = WorldStore(tmp_path / "w.db")
    ADVENTURE.set("a")
    store.set_meta("play", {"turn": 3})
    store.save_quests([{"id": "q1", "status": "active"}, {"id": "q2", "status": "offered"}])
    store.save_standings({"npc1": {"affinity": 20}})
    ADVENTURE.set("b")
    assert store.get_meta("play") is None and store.list_quests() == [] and store.standings() == {}
    store.set_world_meta("revealed", [[1, 1]])
    assert store.get_meta("revealed") == [[1, 1]]  # a new adventure starts from the world's fog
    assert store.get_adventure_meta("a", "play") == {"turn": 3}
    assert [q["id"] for q in store.list_quests("a")] == ["q1", "q2"]  # in order
    store.save_parties({"a": {"id": "a", "members": ["a", "b"]}})
    assert store.list_parties()["a"]["members"] == ["a", "b"]
    store.forget_adventure("a")
    assert store.list_quests("a") == [] and store.standings("a") == {} and store.get_adventure_meta("a", "play") is None
    ADVENTURE.set("")


def test_deeds_reach_the_chronicle_and_private_events_do_not(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = client.app.state.app.worlds.open(wid)
    ADVENTURE.set(pc["id"])
    HERO.set(pc["id"])
    store.log_event("equip", {"item_id": "x"})  # private: not news
    q = {"id": "q1", "title": "The Lost Bell", "giver": "Old Hanna", "status": "active", "objectives": [],
         "reward": {"xp": 10, "gold": 5}}
    store.save_quests([q])
    hero = store.get_character(pc["id"])
    qst._complete(store, q, hero, [], 1)
    chron.boss_slain(store, {"id": "b1", "name": "the Ash Wyrm", "hex": [3, 4]}, world_boss=True)
    chron.level_reached(store, hero, 9)  # not a milestone
    chron.level_reached(store, hero, 10)
    chron.news(store, [{"day": 4, "kind": "boom", "text": "Harrowgate's markets boom.", "about": []}])

    got = client.get(f"/api/worlds/{wid}/play/chronicle").json()
    texts = [e["text"] for e in got]
    assert texts == [
        "Harrowgate's markets boom.",
        f"{pc['name']} reached level 10.",
        f"{pc['name']} slew the world boss the Ash Wyrm.",
        f"{pc['name']} finished “The Lost Bell” for Old Hanna.",
    ]
    assert got[1]["hero_id"] == pc["id"] and got[2]["hex"] == [3, 4] and got[0]["day"] == 4
    assert got[3]["day"] == 1  # deeds are dated by the world's clock
    newer = client.get(f"/api/worlds/{wid}/play/chronicle", params={"after": got[1]["id"]}).json()
    assert [e["text"] for e in newer] == ["Harrowgate's markets boom."]
    private = store.events(adventure=pc["id"], kinds=("equip",))
    assert private and private[0]["scope"] == "private"
