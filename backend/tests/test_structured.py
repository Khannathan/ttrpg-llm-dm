import json

import httpx
import pytest
import respx
from pydantic import BaseModel, Field

from app.config import LLMSettings, ModelProfile
from app.domain import ClampedInt
from app.llm.client import LLMUnavailable
from app.llm.models import ModelNotFound, resolve_model_key
from app.llm.structured import LMStudioService, StructuredOutputError, extract_json, llm_schema
from app.worldgen.schemas import Race, RaceList

BASE = "http://lmstudio.test"


class Mini(BaseModel):
    name: str
    level: ClampedInt(1, 5)
    tags: list[str] = Field(min_length=1)


def settings(**kw) -> LLMSettings:
    return LLMSettings(
        base_url=BASE,
        worldgen=ModelProfile(model="google/gemma-4-26b-a4b"),
        dm=ModelProfile(model="google/gemma-4-12b"),
        **kw,
    )


def chat_reply(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def models_payload(loaded: dict[str, bool]) -> dict:
    return {
        "models": [
            {"type": "llm", "key": key, "loaded_instances": [{"id": key, "config": {}}] if is_loaded else []}
            for key, is_loaded in loaded.items()
        ]
    }


def test_extract_json_tolerates_fences_and_chatter():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('Sure!\n```json\n{"a": 2}\n```') == {"a": 2}
    assert extract_json('Here you go: {"a": 3} hope that helps') == {"a": 3}
    assert extract_json('<think>hmm {"x":0}</think>{"a": 4}') == {"a": 4}
    with pytest.raises(json.JSONDecodeError):
        extract_json("no json here")


def test_llm_schema_is_inlined_and_strict():
    schema = llm_schema(RaceList)
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text
    race = schema["properties"]["races"]["items"]
    assert race["additionalProperties"] is False
    assert set(race["required"]) == set(Race.model_fields)
    speed = race["properties"]["speed"]
    assert speed["minimum"] == 20 and speed["maximum"] == 40


def test_numbers_are_clamped_not_rejected():
    assert Mini.model_validate({"name": "x", "level": 9, "tags": ["a"]}).level == 5
    assert Mini.model_validate({"name": "x", "level": "0", "tags": ["a"]}).level == 1


def test_alignment_and_enum_text_are_normalised():
    race = RaceList.model_validate(
        {
            "races": [
                {
                    "name": "Mirefolk", "description": "d", "appearance": "a", "culture": "c", "homeland": "h",
                    "size": "Medium", "speed": 30, "lifespan_years": 90,
                    "ability_bonuses": [{"ability": "WIS", "bonus": 2}],
                    "traits": [{"name": "t", "description": "d"}],
                    "typical_alignment": "Chaotic-Good", "playable": True,
                }
            ]
        }
    ).races[0]
    assert race.size.value == "medium"
    assert race.typical_alignment.value == "chaotic good"


def test_resolve_model_key():
    keys = ["google/gemma-4-12b-it", "google/gemma-4-26b-a4b-it-qat", "qwen/qwen3-8b"]
    assert resolve_model_key("google/gemma-4-12b-it", keys) == "google/gemma-4-12b-it"
    assert resolve_model_key("gemma-4-26b-a4b", keys) == "google/gemma-4-26b-a4b-it-qat"
    assert resolve_model_key("Gemma 4 12B", keys) == "google/gemma-4-12b-it"
    assert resolve_model_key("llama", keys) is None


@respx.mock
async def test_retries_with_error_feedback_then_succeeds():
    respx.get(f"{BASE}/api/v1/models").mock(
        return_value=httpx.Response(200, json=models_payload({"google/gemma-4-26b-a4b": True}))
    )
    chat = respx.post(f"{BASE}/v1/chat/completions").mock(
        side_effect=[chat_reply('{"name": "x"}'), chat_reply('{"name": "Bram", "level": 3, "tags": ["a"]}')]
    )
    svc = LMStudioService(settings())
    result = await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert result.name == "Bram"
    assert chat.call_count == 2
    second = json.loads(chat.calls[1].request.content)
    assert second["response_format"]["type"] == "json_schema"
    assert "not valid JSON" in second["messages"][-1]["content"]
    assert second["temperature"] < json.loads(chat.calls[0].request.content)["temperature"]


@respx.mock
async def test_gives_up_after_max_retries():
    respx.get(f"{BASE}/api/v1/models").mock(
        return_value=httpx.Response(200, json=models_payload({"google/gemma-4-26b-a4b": True}))
    )
    respx.post(f"{BASE}/v1/chat/completions").mock(return_value=chat_reply("I refuse"))
    svc = LMStudioService(settings(max_retries=2))
    with pytest.raises(StructuredOutputError):
        await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()


@respx.mock
async def test_swaps_models_so_only_one_is_loaded():
    respx.get(f"{BASE}/api/v1/models").mock(
        return_value=httpx.Response(
            200, json=models_payload({"google/gemma-4-26b-a4b": True, "google/gemma-4-12b": False})
        )
    )
    unload = respx.post(f"{BASE}/api/v1/models/unload").mock(
        return_value=httpx.Response(200, json={"instance_id": "google/gemma-4-26b-a4b"})
    )
    load = respx.post(f"{BASE}/api/v1/models/load").mock(
        return_value=httpx.Response(200, json={"instance_id": "google/gemma-4-12b", "status": "loaded"})
    )
    chat = respx.post(f"{BASE}/v1/chat/completions").mock(return_value=chat_reply("Welcome, traveler."))
    svc = LMStudioService(settings())
    text = await svc.generate_text("dm", [{"role": "user", "content": "hi"}])
    await svc.aclose()
    assert text == "Welcome, traveler."
    assert json.loads(unload.calls[0].request.content) == {"instance_id": "google/gemma-4-26b-a4b"}
    assert json.loads(load.calls[0].request.content)["model"] == "google/gemma-4-12b"
    assert json.loads(chat.calls[0].request.content)["model"] == "google/gemma-4-12b"


@respx.mock
async def test_missing_model_is_a_clear_error():
    respx.get(f"{BASE}/api/v1/models").mock(
        return_value=httpx.Response(200, json=models_payload({"qwen/qwen3-8b": False}))
    )
    svc = LMStudioService(settings())
    with pytest.raises(ModelNotFound, match="qwen/qwen3-8b"):
        await svc.generate_text("dm", [{"role": "user", "content": "hi"}])
    await svc.aclose()


@respx.mock
async def test_old_lm_studio_without_rest_api_falls_back_to_jit():
    respx.get(f"{BASE}/api/v1/models").mock(return_value=httpx.Response(404))
    chat = respx.post(f"{BASE}/v1/chat/completions").mock(return_value=chat_reply("ok"))
    svc = LMStudioService(settings())
    assert await svc.generate_text("dm", [{"role": "user", "content": "hi"}]) == "ok"
    await svc.aclose()
    assert json.loads(chat.calls[0].request.content)["model"] == "google/gemma-4-12b"


@respx.mock
async def test_unreachable_server_says_how_to_fix():
    respx.get(f"{BASE}/api/v1/models").mock(side_effect=httpx.ConnectError("refused"))
    svc = LMStudioService(settings())
    with pytest.raises(LLMUnavailable, match="start its local server"):
        await svc.generate_text("dm", [{"role": "user", "content": "hi"}])
    await svc.aclose()
