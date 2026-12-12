"""The DM does less bookkeeping: a short answer sketch instead of the JSON schema, a journal
written after the turn from story lines only, fights summed up instead of blow by blow,
and the game filling in item kinds, foe details and a lead to follow."""

import asyncio
import json

from conftest import as_hero

from app.play.hubs import story as session_story
from app.llm.structured import answer_shape, llm_schema, with_shape
from app.play import dm as dm_
from app.play import session
from app.play.dm import DMTurn, PartyTurn
from app.rules.items import guess_base
from app.storage.world_store import WorldStore
from tests.test_play import game, quiet_turn  # noqa: F401  (the fixture)


# ---- the answer's shape -------------------------------------------------------------------


def test_answer_shape_is_a_short_sketch_not_the_schema():
    shape = answer_shape(PartyTurn)
    schema = json.dumps(llm_schema(PartyTurn), separators=(",", ":"))
    assert len(shape) < 0.7 * len(schema)
    assert '"properties"' not in shape and '"type"' not in shape
    assert '"narration": string,' in shape
    assert '"dc": integer 5 to 25' in shape
    # Fields the model may leave out say so; required ones don't.
    assert '"reputation": [' in shape and "(optional) Whose view" in shape
    assert "(optional) What happens next" not in shape
    # No comma after the last field of an object, so the sketch reads as JSON.
    assert '"roller": string // (optional)' in shape


def test_shape_joins_the_system_prompt_which_stays_the_same_between_turns():
    msgs = [{"role": "system", "content": "Rules."}, {"role": "user", "content": "Turn 1"}]
    shaped = with_shape(msgs, "SHAPE")
    assert shaped[0]["content"] == "Rules.\n\nSHAPE" and shaped[1] == msgs[1]
    assert msgs[0]["content"] == "Rules."  # the caller's list is untouched
    assert with_shape([{"role": "user", "content": "x"}], "SHAPE")[0] == {"role": "system", "content": "SHAPE"}


def test_dm_answers_can_leave_out_what_doesnt_apply():
    turn = DMTurn.model_validate({"narration": "Rain."})
    assert turn.check is None and not turn.needs_check
    assert turn.enemies == [] and turn.items_found == [] and turn.suggestions == []
    asks = DMTurn.model_validate(
        {"narration": "A ledge.", "check": {"skill": "athletics", "dc": 12, "reason": "climb", "mode": "normal"}}
    )
    assert asks.needs_check and asks.check.dc == 12
    party = PartyTurn.model_validate({"narration": "Rain."})
    assert party.companions == []


# ---- what the game fills in -----------------------------------------------------------------


def test_found_items_get_their_kind_from_their_name():
    assert guess_base("Grandmother's bone-handled knife") == "dagger"
    assert guess_base("A greater healing draught") == "greater_healing_potion"
    assert guess_base("Vial of red tonic") == "healing_potion"
    assert guess_base("Rusted chain shirt") == "chain_shirt"
    assert guess_base("The Warden's buckler") == "shield"
    assert guess_base("Locket", "A silver locket set with a ruby") == "treasure"
    assert guess_base("Old map of the coast") == "trinket"


def test_items_found_in_play_get_stats(game):  # noqa: F811
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    dm.turns.append(quiet_turn("You pry it loose.", items_found=[{"name": "Smuggler's cutlass", "description": "Notched."}]))
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I take the blade"}).json()
    item = next(i for i in state["character"]["inventory"] if i["name"] == "Smuggler's cutlass")
    assert item["base"] == "shortsword" and item["damage"]


def test_foes_the_world_knows_bring_their_own_details(game):  # noqa: F811
    client, wid, pc, _ = game
    from app.main import app

    store = app.state.app.worlds.open(wid)
    region = store.list_entities("region")[0]
    foe = {"name": "Mire hag", "threat": "elite", "attack_name": "rotting claws", "ranged": False, "description": "Reeks."}
    region["data"]["foes"] = [foe, {"name": "Reed archer", "threat": "minion", "attack_name": "a reed bow", "ranged": True, "description": ""}]
    store.put_entity("region", region["name"], region["data"], region["id"])
    specs = session.foe_specs(store, [{"name": "the Mire Hag", "threat": "boss", "count": 1}, {"name": "Reed archers", "threat": "minion", "count": 2}, {"name": "Stray dog", "threat": "minion", "count": 1}])
    assert specs[0]["attack_name"] == "rotting claws" and specs[0]["threat"] == "boss"  # the DM's tier stands
    assert specs[1]["ranged"] is True and specs[1]["attack_name"] == "a reed bow"
    assert specs[2]["attack_name"] == "an attack" and specs[2]["ranged"] is False


def test_the_game_adds_a_lead_to_the_dms_suggestions(game):  # noqa: F811
    client, wid, pc, dm = game
    start = client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]}).json()
    from app.main import app

    store = app.state.app.worlds.open(wid)
    town = start["character"]["location"]["settlement_id"]
    store.put_entity("npc", "Old Hessa", {"occupation": "innkeeper", "settlement_id": town})
    dm.turns.append(quiet_turn("The inn is warm.", suggestions=["Order a drink", "Listen to the bard", "A third one"]))
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I look around"}).json()
    chips = state["play"]["suggestions"]
    locals_ = {n["name"] for n in store.list_entities("npc") if n["data"].get("settlement_id") == town}
    assert chips[:2] == ["Order a drink", "Listen to the bard"]  # the DM's two,
    assert chips[2].startswith("Talk to ") and chips[2][8:] in locals_  # and someone who lives here


# ---- what the DM reads -----------------------------------------------------------------------


def _log(store: WorldStore, kind: str, text: str, data: dict | None = None) -> None:
    store.add_message(kind, text, data or {}, 1)


def test_fights_reach_the_dm_as_their_start_and_end_only(tmp_path):
    store = WorldStore(tmp_path / "w.db")
    _log(store, "player", "I draw steel")
    _log(store, "combat", "Combat! You face Bandit 1, Bandit 2.", {"event": "start"})
    for i in range(12):
        _log(store, "combat", f"Bandit {i % 2 + 1} attacks Ysolde: 1d20+3 = 9 vs AC 15. Miss.", {"type": "attack"})
    _log(store, "combat", "Victory. You gain 50 XP and find 7 gold.", {"event": "end", "status": "victory"})
    _log(store, "discovery", "New in your codex: Saltgate")
    _log(store, "dm", "The bandits lie still.")
    texts = [m["text"] for m in dm_.recent_lines(store, 0)]
    assert texts == ["I draw steel", "Combat! You face Bandit 1, Bandit 2.", "Victory. You gain 50 XP and find 7 gold.", "The bandits lie still."]


def test_recent_events_run_from_the_journal_on_with_notices_among_them(tmp_path):
    store = WorldStore(tmp_path / "w.db")
    for i in range(6):
        _log(store, "player", f"I do thing {i}")
        _log(store, "reputation", f"Mara thinks better of you ({i})")
        _log(store, "dm", f"Answer {i}")
    texts = [m["text"] for m in dm_.recent_lines(store, 0)]
    assert texts[0] == "I do thing 0" and texts[-1] == "Answer 5" and "Mara thinks better of you (3)" in texts
    # Everything after the journal's last note, and nothing before it.
    later = [m for m in store.list_messages() if m["text"] == "Answer 2"][0]["id"]
    assert dm_.recent_lines(store, later)[0]["text"] == "I do thing 3"
    # A journal that fell far behind doesn't flood the prompt.
    for i in range(6, 30):
        _log(store, "player", f"I do thing {i}")
        _log(store, "dm", f"Answer {i}")
    story = [m for m in dm_.recent_lines(store, 0) if m["kind"] in dm_.STORY_KINDS]
    assert len(story) == dm_.SUMMARIZE_AFTER + 6 and story[-1]["text"] == "Answer 29"


# ---- the journal -----------------------------------------------------------------------------


class Journal:
    """A stand-in model that writes numbered journal notes."""

    def __init__(self):
        self.asks: list[str] = []

    async def generate_json(self, role, schema, messages, *, temperature=None):
        self.asks.append(messages[-1]["content"])
        return schema.model_validate({"summary": f"Note {len(self.asks)}. " + "x" * 400})


def test_journal_counts_story_lines_and_appends_short_notes(tmp_path):
    store = WorldStore(tmp_path / "w.db")
    llm = Journal()
    for i in range(30):  # game notices don't bring the journal any closer
        _log(store, "combat", f"blow {i}", {"type": "attack"})
    for i in range(7):
        _log(store, "player", f"I do thing {i}")
        _log(store, "dm", f"Answer {i}")
    assert asyncio.run(dm_.maybe_summarize(llm, store)) is False and not llm.asks
    _log(store, "player", "I do thing 7")
    assert asyncio.run(dm_.maybe_summarize(llm, store)) is True
    ask = llm.asks[-1]
    assert "I do thing 0" in ask and "blow 3" not in ask and "under 80 words" in ask
    assert "I do thing 5" not in ask  # the last story lines stay word for word instead
    first = store.get_meta("summary")
    assert first["text"].startswith("Note 1.")
    for i in range(8, 20):
        _log(store, "player", f"I do thing {i}")
        _log(store, "dm", f"Answer {i}")
    asyncio.run(dm_.maybe_summarize(llm, store))
    notes = store.get_meta("summary")["text"]
    assert notes.startswith("Note 1.") and "\nNote 2." in notes and notes.count("Note") == 2


def test_long_notes_are_condensed(tmp_path):
    store = WorldStore(tmp_path / "w.db")
    store.set_meta("summary", {"text": "old " * 450, "upto_id": 0})
    llm = Journal()
    for i in range(10):
        _log(store, "player", f"I do thing {i}")
        _log(store, "dm", f"Answer {i}")
    asyncio.run(dm_.maybe_summarize(llm, store))
    assert len(llm.asks) == 2 and "Condense" in llm.asks[1]
    assert store.get_meta("summary")["text"].startswith("Note 2.")


def test_the_journal_is_written_after_the_turn_is_answered(game):  # noqa: F811
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    started = asyncio.Event()
    release = asyncio.Event()
    real = dm_.maybe_summarize

    async def slow(llm, store):
        started.set()
        await release.wait()
        return await real(llm, store)

    session_story.maybe_summarize = slow
    try:
        state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I wait"})
        assert state.status_code == 200  # answered while the journal is still being written
        assert session._journaling
        client.portal.call(release.set)  # type: ignore[attr-defined]
    finally:
        session_story.maybe_summarize = real
