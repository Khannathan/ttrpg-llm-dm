"""Replies Gemma really sent through LM Studio (from Aaron's llm-replies.jsonl, 2026-12-08)
that used to fail world creation or the backstory draft."""

import json
from pathlib import Path

import httpx
import pytest
import respx

from app.characters.backstory import BackstoryDraft
from app.llm.structured import LMStudioService, extract_json, llm_schema, salvage_json, unwrap
from app.worldgen.schemas import ClassList, NatureList, RegionList, SettlementList, SkillNames, StatusList, Text
from tests.test_structured import BASE, loaded_worldgen, settings, thinking_reply

REPLIES = json.loads((Path(__file__).parent / "fixtures" / "real_replies.json").read_text(encoding="utf-8"))


def parse(model, key):
    return model.model_validate(unwrap(extract_json(REPLIES[key]["content"]), llm_schema(model)))


def test_class_without_magic_may_leave_out_its_magic_source():
    classes = parse(ClassList, "class_list_no_magic_source").classes
    warden = classes[0]
    assert warden.name == "Glacier-Warden" and not warden.uses_magic and warden.magic_source == ""
    assert classes[1].magic_source == "The Primordial Frost"


def test_settlement_without_notable_places_is_kept():
    towns = parse(SettlementList, "settlements_without_places").settlements
    assert len(towns) == 14 and towns[8].notable_places == []


def test_skill_whose_name_was_written_as_a_second_text_key_gets_the_standard_name():
    skills = parse(SkillNames, "skill_names_text_twice").skills
    assert [s.slot.value for s in skills][4] == "hunting"
    assert skills[4].name == "Hunting" and "frost-beasts" in skills[4].text
    assert skills[0].name == "Frost-Delving"


def test_backstory_stuck_in_a_loop_is_salvaged_to_its_last_full_sentence():
    raw = REPLIES["backstory_curly_quote_loop"]["content"]
    with pytest.raises(json.JSONDecodeError):
        extract_json(raw)  # the personality string never closes, then zeros to the limit
    draft = BackstoryDraft.model_validate(salvage_json(raw))
    assert draft.backstory.startswith("Khannathan") and draft.backstory.endswith("measure of peace.")
    assert draft.personality.endswith(".") and "000" not in draft.personality
    assert draft.appearance.endswith(".")


def test_salvage_closes_what_is_open_and_drops_a_half_written_item():
    assert salvage_json('{"a": [1, 2], "b": "one. two') == {"a": [1, 2], "b": "one."}
    assert salvage_json('{"items": [{"n": 1}, {"n": 2}, {"n":') == {"items": [{"n": 1}, {"n": 2}]}
    assert salvage_json('Here: {"a": "x"} and more') == {"a": "x"}
    with pytest.raises(json.JSONDecodeError):
        salvage_json("no json at all")


def test_region_list_cut_off_inside_a_foe_keeps_the_regions_before_it():
    # 2026-12-10, thinking on: the reply ran out of tokens halfway through region 11's
    # second foe. The longest repair keeps that half foe (no "ranged", no "description"),
    # which fails the schema; stepping back keeps the whole regions before it (region 11
    # may stay too, now that a region's foes are optional and come from the pools).
    raw = REPLIES["region_list_cut_mid_foe"]["content"]
    with pytest.raises(json.JSONDecodeError):
        extract_json(raw)
    kept = LMStudioService._salvage(None, RegionList, raw, llm_schema(RegionList))  # type: ignore[arg-type]
    assert kept is not None and len(kept.regions) in (10, 11)
    assert kept.regions[0].name == "The Rime-Waste" and kept.regions[9].name == "Crimson Crags"


def test_docile_animals_may_leave_out_threat_and_attack():
    # 2026-12-10: Gemma wrote no threat or attack for docile animals (or "none").
    regions = parse(NatureList, "nature_list_docile_without_threat").regions
    assert len(regions) == 9
    hare = regions[0].animals[0]
    assert hare.temperament.value == "docile" and hare.threat.value == "standard" and hare.attack_name == ""


def test_reply_that_stopped_mid_string_keeps_its_whole_items():
    # Finish "stop", yet the reply ends inside a string: salvaged like a cut-off one.
    raw = REPLIES["nature_list_stopped_mid_string"]["content"]
    with pytest.raises(json.JSONDecodeError):
        extract_json(raw)
    kept = LMStudioService._salvage(None, NatureList, raw, llm_schema(NatureList))  # type: ignore[arg-type]
    assert kept is not None and kept.regions[0].region == "Oakhaven Basin"
    assert all(a.description for a in kept.regions[0].animals)


def test_invented_statuses_without_linger_or_with_a_status_as_a_part():
    # 2026-12-10: no "linger" on any status, "like" missing on some, and "restrained" given
    # as a part. The schema fills them in; the game's checks drop what still can't work.
    from app.play.cards import statuses as st
    from app.worldgen import statuses

    found = parse(StatusList, "status_list_without_linger").statuses
    assert len(found) == 15 and found[0].linger.value == "none"
    bind = next(s for s in found if s.name == "Sanctum's Bind")
    assert [p.part for p in bind.parts] == ["short_reach", "weaker"]
    defs, _ = st.check_all([statuses._flat(x) for x in StatusList(statuses=found).model_dump(mode="json")["statuses"]])
    assert len(defs) >= 10


def test_last_resort_keeps_the_valid_items_of_a_list():
    from app.llm.structured import _drop_bad_items
    from pydantic import ValidationError

    data = {"settlements": [{"name": "A"}, {"bad": 1}, {"name": "C"}]}
    from pydantic import BaseModel

    class Town(BaseModel):
        name: str

    class Towns(BaseModel):
        settlements: list[Town]

    with pytest.raises(ValidationError) as info:
        Towns.model_validate(data)
    assert _drop_bad_items(data, info.value)
    assert [t.name for t in Towns.model_validate(data).settlements] == ["A", "C"]


def test_long_text_is_trimmed_at_a_sentence_end():
    from pydantic import TypeAdapter

    trim = TypeAdapter(Text(40)).validate_python
    assert trim("First sentence is here. Second one runs on and on.") == "First sentence is here."
    assert trim("x" * 50) == "x" * 39 + "…"


@respx.mock
async def test_cut_off_backstory_is_used_without_another_try():
    loaded_worldgen()
    chat = respx.post(f"{BASE}/v1/chat/completions").mock(
        return_value=thinking_reply(REPLIES["backstory_curly_quote_loop"]["content"], "", finish="length")
    )
    svc = LMStudioService(settings())
    draft = await svc.generate_json("worldgen", BackstoryDraft, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert chat.call_count == 1 and draft.backstory.endswith("measure of peace.")


@respx.mock
async def test_cut_off_reply_that_cannot_be_saved_is_asked_afresh_not_echoed():
    loaded_worldgen()
    chat = respx.post(f"{BASE}/v1/chat/completions").mock(
        side_effect=[
            thinking_reply('{"backstory": "Born in', "", finish="length"),
            thinking_reply('{"backstory": "Born.", "appearance": "Tall.", "personality": "Calm."}', ""),
        ]
    )
    svc = LMStudioService(settings())
    draft = await svc.generate_json("worldgen", BackstoryDraft, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert draft.personality == "Calm."
    second = json.loads(chat.calls[1].request.content)
    assert all(m["role"] != "assistant" for m in second["messages"])
    assert "cut off" in second["messages"][-1]["content"]
