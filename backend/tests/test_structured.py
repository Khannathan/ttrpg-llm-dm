import asyncio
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
        # "auto" keeps the OpenAI-compatible endpoint; native chat is tested separately.
        worldgen=ModelProfile(model="google/gemma-4-26b-a4b", reasoning=kw.pop("reasoning", "auto")),
        dm=ModelProfile(model="google/gemma-4-12b", reasoning="auto"),
        # "model": keep each profile's own setting (world creation's default is now "off").
        thinking=kw.pop("thinking", {"worldgen": "model", "drafts": "model", "names": "off", "art": "off", "play": "model"}),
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
    life = race["properties"]["lifespan_years"]
    assert life["minimum"] == 20 and life["maximum"] == 2000
    # Numbers the game sets itself aren't asked of the model.
    assert "speed" not in race["properties"] and "ability_bonuses" not in race["properties"]


def test_numbers_are_clamped_not_rejected():
    assert Mini.model_validate({"name": "x", "level": 9, "tags": ["a"]}).level == 5
    assert Mini.model_validate({"name": "x", "level": "0", "tags": ["a"]}).level == 1


def test_alignment_and_enum_text_are_normalised():
    race = RaceList.model_validate(
        {
            "races": [
                {
                    "name": "Mirefolk", "description": "d", "appearance": "a", "culture": "c", "homeland": "h",
                    "size": "Medium", "lifespan_years": 90,
                    "best_ability": "WIS", "second_ability": "CON",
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


# ---- thinking models ------------------------------------------------------------------


def thinking_reply(content: str, reasoning: str, finish: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {"content": content, "reasoning_content": reasoning},
                    "finish_reason": finish,
                }
            ],
            "usage": {"completion_tokens": 10},
        },
    )


def loaded_worldgen():
    respx.get(f"{BASE}/api/v1/models").mock(
        return_value=httpx.Response(200, json=models_payload({"google/gemma-4-26b-a4b": True}))
    )


def test_strip_thinking_handles_gemma_and_think_tags():
    from app.llm.structured import strip_thinking

    assert strip_thinking('<|channel>thought\nLet me plan<channel|>{"a": 1}') == '{"a": 1}'
    assert strip_thinking('<think>hm</think>\n{"a": 2}') == '{"a": 2}'
    assert strip_thinking('half a thought</think>{"a": 3}') == '{"a": 3}'
    assert extract_json('<|channel>thought {"x": 0} <channel|>{"a": 4}') == {"a": 4}


@respx.mock
async def test_answer_in_the_reasoning_field_is_used(tmp_path):
    from app.llm.structured import ReplyLog

    loaded_worldgen()
    chat = respx.post(f"{BASE}/v1/chat/completions").mock(
        return_value=thinking_reply("", '{"name": "Bram", "level": 2, "tags": ["a"]}')
    )
    log = ReplyLog(tmp_path / "replies.jsonl")
    svc = LMStudioService(settings(), reply_log=log)
    result = await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert result.name == "Bram" and chat.call_count == 1
    entry = json.loads(log.path.read_text().splitlines()[0])
    assert entry["schema"] == "Mini" and entry["content"] == "" and "Bram" in entry["reasoning"]


@respx.mock
async def test_out_of_tokens_while_thinking_retries_with_room_and_no_grammar(tmp_path):
    from app.llm.structured import ReplyLog

    loaded_worldgen()
    chat = respx.post(f"{BASE}/v1/chat/completions").mock(
        side_effect=[
            thinking_reply("", "Let me think about races... " * 50, finish="length"),
            thinking_reply('{"name": "Bram", "level": 9, "tags": ["a"]}', "short plan"),
        ]
    )
    svc = LMStudioService(settings(), reply_log=ReplyLog(tmp_path / "r.jsonl"))
    result = await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert result.level == 5
    first, second = (json.loads(c.request.content) for c in chat.calls)
    assert "response_format" in first and "response_format" not in second
    assert second["max_tokens"] > first["max_tokens"]
    assert "ANSWER FORMAT" in second["messages"][0]["content"]  # the shape rides in the system prompt
    # The empty reply isn't fed back to the model as if it were an answer.
    assert all(m["role"] != "assistant" for m in second["messages"])


@respx.mock
async def test_empty_replies_explain_and_point_to_the_log(tmp_path):
    from app.llm.structured import ReplyLog

    loaded_worldgen()
    respx.post(f"{BASE}/v1/chat/completions").mock(
        return_value=thinking_reply("", "", finish="length")
    )
    log = ReplyLog(tmp_path / "r.jsonl")
    svc = LMStudioService(settings(max_retries=3), reply_log=log)
    with pytest.raises(StructuredOutputError) as err:
        await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert "max_tokens" in str(err.value) and str(log.path) in str(err.value)
    assert len(log.path.read_text().splitlines()) == 3


@respx.mock
async def test_plain_text_falls_back_to_reasoning():
    loaded_worldgen()
    respx.post(f"{BASE}/v1/chat/completions").mock(
        return_value=thinking_reply("", "The tavern is warm.")
    )
    svc = LMStudioService(settings())
    assert await svc.generate_text("worldgen", [{"role": "user", "content": "go"}]) == "The tavern is warm."
    await svc.aclose()


# ---- reasoning off, through LM Studio's native chat ---------------------------------


def native_reply(content: str, reasoning: str = "", out_tokens: int = 40) -> httpx.Response:
    output = ([{"type": "reasoning", "content": reasoning}] if reasoning else []) + [
        {"type": "message", "content": content}
    ]
    return httpx.Response(
        200,
        json={
            "output": output,
            "stats": {"total_output_tokens": out_tokens, "reasoning_output_tokens": 0},
        },
    )


@respx.mock
async def test_reasoning_off_uses_native_chat_with_answer_shape_in_system_prompt(tmp_path):
    from app.llm.structured import ReplyLog

    loaded_worldgen()
    native = respx.post(f"{BASE}/api/v1/chat").mock(
        return_value=native_reply('{"name": "Bram", "level": 2, "tags": ["a"]}')
    )
    log = ReplyLog(tmp_path / "r.jsonl")
    svc = LMStudioService(settings(reasoning="off"), reply_log=log)
    msgs = [{"role": "system", "content": "Be a DM."}, {"role": "user", "content": "go"}]
    result = await svc.generate_json("worldgen", Mini, msgs)
    text = await svc.generate_text("worldgen", msgs)
    await svc.aclose()
    assert result.name == "Bram" and text.startswith("{")
    body = json.loads(native.calls[0].request.content)
    assert body["reasoning"] == "off" and body["store"] is False
    # The answer's shape goes at the end of the system prompt (the part that stays the same
    # between turns, so LM Studio can reuse it), not after the conversation.
    assert body["system_prompt"].startswith("Be a DM.\n\nANSWER FORMAT")
    assert '"name": string' in body["system_prompt"] and '"level": integer' in body["system_prompt"]
    assert body["input"] == "go"  # the conversation alone
    assert "response_format" not in body
    entry = json.loads(log.path.read_text().splitlines()[0])
    assert entry["endpoint"] == "native" and "reasoning off" in entry["mode"]


@respx.mock
async def test_refused_reasoning_setting_falls_back_to_openai_endpoint():
    loaded_worldgen()
    native = respx.post(f"{BASE}/api/v1/chat").mock(
        return_value=httpx.Response(400, json={"error": "Model does not support reasoning setting off"})
    )
    openai = respx.post(f"{BASE}/v1/chat/completions").mock(
        return_value=chat_reply('{"name": "Bram", "level": 2, "tags": ["a"]}')
    )
    svc = LMStudioService(settings(reasoning="off"))
    for _ in range(2):
        await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert native.call_count == 1 and openai.call_count == 2  # asked once, then remembered
    assert "response_format" in json.loads(openai.calls[0].request.content)


@respx.mock
async def test_native_reply_that_hits_the_limit_gets_more_room():
    loaded_worldgen()
    native = respx.post(f"{BASE}/api/v1/chat").mock(
        side_effect=[
            native_reply('{"name": "Br', out_tokens=4096),
            native_reply('{"name": "Bram", "level": 2, "tags": ["a"]}'),
        ]
    )
    svc = LMStudioService(settings(reasoning="off"))
    await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    first, second = (json.loads(c.request.content) for c in native.calls)
    assert second["max_output_tokens"] > first["max_output_tokens"]
    # The broken-off reply isn't shown back (the model would copy it); it's asked afresh.
    assert "YOUR EARLIER REPLY" not in second["input"] and "cut off" in second["input"]


def test_answers_wrapped_like_the_schema_are_unwrapped():
    from app.llm.structured import unwrap

    schema = llm_schema(Mini)
    real = {"name": "Bram", "level": 2, "tags": ["a"]}
    # Seen from Gemma 4 with the schema in the prompt.
    assert unwrap({"properties": real}, schema) == real
    assert unwrap({"Mini": real}, schema) == real
    assert unwrap({"type": "object", "properties": real}, schema) == real
    assert unwrap(real, schema) == real
    assert unwrap({"other": 1}, schema) == {"other": 1}


@respx.mock
async def test_native_reply_wrapped_in_properties_is_accepted():
    loaded_worldgen()
    respx.post(f"{BASE}/api/v1/chat").mock(
        return_value=native_reply('```json\n{"properties": {"name": "Bram", "level": 2, "tags": ["a"]}}\n```')
    )
    svc = LMStudioService(settings(reasoning="off"))
    result = await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert result.name == "Bram"


# ---- streaming the narration ------------------------------------------------------------


class Turn(BaseModel):
    narration: str
    flag: bool


def sse(events: list[tuple[str, dict]]) -> httpx.Response:
    body = "".join(
        (f"event: {name}\n" if name else "") + f"data: {json.dumps(data)}\n\n" for name, data in events
    )
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


def test_partial_narration_from_unfinished_json():
    from app.llm.structured import partial_string_field as p

    assert p('{"narr') == ""
    assert p('{"narration": "The door') == "The door"
    assert p('{"narration": "She said \\"run') == 'She said "run'
    assert p('{"narration":"a\\nb\\u00e9 c\\') == "a\nbé c"
    assert p('{"narration": "Done.", "flag": true}') == "Done."


@respx.mock
async def test_native_chat_streams_narration_to_the_sink():
    from app.llm.structured import STREAM_SINK

    loaded_worldgen()
    answer = '{"narration": "The bridge creaks. You hold your breath.", "flag": false}'
    pieces = [answer[i : i + 7] for i in range(0, len(answer), 7)]
    events = [("chat.start", {"type": "chat.start"})]
    events += [("message.delta", {"type": "message.delta", "content": p}) for p in pieces]
    events.append(
        ("chat.end", {"type": "chat.end", "result": {"output": [{"type": "message", "content": answer}], "stats": {"total_output_tokens": 30}}})
    )
    native = respx.post(f"{BASE}/api/v1/chat").mock(return_value=sse(events))
    seen: list[str] = []
    token = STREAM_SINK.set(seen.append)
    try:
        svc = LMStudioService(settings(reasoning="off"))
        result = await svc.generate_json("worldgen", Turn, [{"role": "user", "content": "go"}])
        await svc.aclose()
    finally:
        STREAM_SINK.reset(token)
    assert json.loads(native.calls[0].request.content)["stream"] is True
    assert result.narration == "The bridge creaks. You hold your breath."
    assert seen[-1] == result.narration and len(seen) > 2
    assert all(seen[i] != seen[i + 1] for i in range(len(seen) - 1))


@respx.mock
async def test_openai_chat_streams_too():
    from app.llm.structured import STREAM_SINK

    loaded_worldgen()
    answer = '{"narration": "Rain.", "flag": true}'
    events = [("", {"choices": [{"delta": {"content": answer[i : i + 5]}}]}) for i in range(0, len(answer), 5)]
    events.append(("", {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"completion_tokens": 9}}))
    body = "".join(f"data: {json.dumps(d)}\n\n" for _, d in events) + "data: [DONE]\n\n"
    route = respx.post(f"{BASE}/v1/chat/completions").mock(
        return_value=httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    )
    seen: list[str] = []
    token = STREAM_SINK.set(seen.append)
    try:
        svc = LMStudioService(settings())
        result = await svc.generate_json("worldgen", Turn, [{"role": "user", "content": "go"}])
        await svc.aclose()
    finally:
        STREAM_SINK.reset(token)
    sent = json.loads(route.calls[0].request.content)
    assert sent["stream"] is True and sent["response_format"]["type"] == "json_schema"
    assert result.flag is True and seen[-1] == "Rain."


@respx.mock
async def test_no_sink_means_no_streaming():
    loaded_worldgen()
    route = respx.post(f"{BASE}/v1/chat/completions").mock(
        return_value=chat_reply('{"narration": "x", "flag": false}')
    )
    svc = LMStudioService(settings())
    await svc.generate_json("worldgen", Turn, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert json.loads(route.calls[0].request.content)["stream"] is False


@respx.mock
async def test_warming_the_dm_loads_it_without_generating():
    respx.get(f"{BASE}/api/v1/models").mock(
        return_value=httpx.Response(
            200, json=models_payload({"google/gemma-4-26b-a4b": True, "google/gemma-4-12b": False})
        )
    )
    unload = respx.post(f"{BASE}/api/v1/models/unload").mock(return_value=httpx.Response(200, json={}))
    load = respx.post(f"{BASE}/api/v1/models/load").mock(
        return_value=httpx.Response(200, json={"instance_id": "google/gemma-4-12b"})
    )
    chat = respx.post(f"{BASE}/v1/chat/completions").mock(return_value=chat_reply("x"))
    svc = LMStudioService(settings())
    assert await svc.warm("dm") == "ready"
    await svc.aclose()
    assert load.called and unload.called and not chat.called


@respx.mock
async def test_warming_without_the_load_endpoint_sends_one_token():
    respx.get(f"{BASE}/api/v1/models").mock(return_value=httpx.Response(404))
    chat = respx.post(f"{BASE}/v1/chat/completions").mock(return_value=chat_reply("x"))
    svc = LMStudioService(settings())
    assert await svc.warm("dm") == "ready"
    await svc.aclose()
    assert json.loads(chat.calls[0].request.content)["max_tokens"] == 1


@respx.mock
async def test_two_machines_keeps_the_other_model_loaded():
    respx.get(f"{BASE}/api/v1/models").mock(
        return_value=httpx.Response(
            200, json=models_payload({"google/gemma-4-26b-a4b": True, "google/gemma-4-12b": False})
        )
    )
    unload = respx.post(f"{BASE}/api/v1/models/unload").mock(return_value=httpx.Response(200, json={}))
    load = respx.post(f"{BASE}/api/v1/models/load").mock(
        return_value=httpx.Response(200, json={"instance_id": "google/gemma-4-12b", "status": "loaded"})
    )
    respx.post(f"{BASE}/v1/chat/completions").mock(return_value=chat_reply("Welcome, traveler."))
    svc = LMStudioService(settings(two_machines=True))
    await svc.generate_text("dm", [{"role": "user", "content": "hi"}])
    await svc.aclose()
    assert load.called and not unload.called


async def test_two_machines_lets_both_models_work_at_once():
    svc = LMStudioService(settings(two_machines=True))
    one = LMStudioService(settings())
    assert svc.gate("dm") is not svc.gate("worldgen")
    assert one.gate("dm") is one.gate("worldgen")
    async with svc.gate("worldgen").use("google/gemma-4-26b-a4b"):
        # World building holds its machine; the DM is not kept waiting.
        await asyncio.wait_for(_enter(svc.gate("dm"), "google/gemma-4-12b"), 0.5)
        assert svc.busy()
    assert not svc.busy()
    await svc.aclose()
    await one.aclose()


async def _enter(gate, model):
    async with gate.use(model):
        return True


def test_background_writing_goes_to_the_world_model_only_with_two_machines():
    from app.llm.structured import side_role

    assert side_role(LMStudioService(settings())) == "dm"
    assert side_role(LMStudioService(settings(two_machines=True))) == "worldgen"
    assert side_role(object()) == "dm"  # the test model


@respx.mock
async def test_a_reply_eaten_by_thinking_is_asked_again_with_thinking_off():
    # 2026-12-11, Aaron's first epic world: RaceList batches spent all 6144 tokens thinking.
    loaded_worldgen()
    native = respx.post(f"{BASE}/api/v1/chat").mock(
        side_effect=[
            native_reply("", reasoning="Let me think about the peoples... " * 200, out_tokens=6144),
            native_reply('{"name": "Bram", "level": 2, "tags": ["a"]}'),
        ]
    )
    svc = LMStudioService(settings(reasoning="on"))
    result = await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    first, second = (json.loads(c.request.content) for c in native.calls)
    assert result.name == "Bram"
    assert first["reasoning"] == "on" and second["reasoning"] == "off"


@respx.mock
async def test_thinking_off_is_skipped_if_the_model_refuses_it():
    loaded_worldgen()
    native = respx.post(f"{BASE}/api/v1/chat").mock(
        side_effect=[
            native_reply("", reasoning="hmm " * 500, out_tokens=6144),
            httpx.Response(400, json={"error": "Model does not support reasoning setting off"}),
            native_reply('{"name": "Bram", "level": 2, "tags": ["a"]}'),
        ]
    )
    svc = LMStudioService(settings(reasoning="on"))
    result = await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert result.name == "Bram" and json.loads(native.calls[2].request.content)["reasoning"] == "on"


@respx.mock
async def test_thinking_on_purpose_gets_three_times_the_room_within_the_context():
    # 2026-12-12: Gemma 4 thinking on spent 4,000+ tokens before answering a 4,096 list.
    loaded_worldgen()
    native = respx.post(f"{BASE}/api/v1/chat").mock(return_value=native_reply('{"name": "Bram", "level": 2, "tags": ["a"]}'))
    s = settings(reasoning="on")
    s.worldgen.max_tokens, s.worldgen.context_length = 4096, 32768
    svc = LMStudioService(s)
    await svc.generate_json("worldgen", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    assert json.loads(native.calls[0].request.content)["max_output_tokens"] == 12288
    s.worldgen.context_length = 8192  # but never past 3/4 of the context
    assert LMStudioService(s)._room("worldgen", s.worldgen) == 6144


def thinking_chat_reply(content: str, thought_tokens: int, finish: str) -> httpx.Response:
    return httpx.Response(200, json={
        "choices": [{"message": {"content": content, "reasoning_content": "Thinking Process: ..."}, "finish_reason": finish}],
        "usage": {"completion_tokens": thought_tokens + 50, "completion_tokens_details": {"reasoning_tokens": thought_tokens}},
    })


@respx.mock
async def test_a_model_that_always_thinks_gets_room_for_it_from_the_first_try():
    # 2026-12-13: Qwen3.5-9B refuses any reasoning setting and thinks ~1,000-2,700 tokens a
    # turn, so every DM turn at 1,000 then 2,000 tokens was cut off before a third try.
    from app.llm.gate import budget

    loaded_dm = respx.get(f"{BASE}/api/v1/models").mock(
        return_value=httpx.Response(200, json=models_payload({"google/gemma-4-12b": True}))
    )
    chat = respx.post(f"{BASE}/v1/chat/completions").mock(
        side_effect=[
            thinking_chat_reply("", 980, "length"),
            thinking_chat_reply('{"name": "Bram", "level": 2, "tags": ["a"]}', 1400, "stop"),
            thinking_chat_reply('{"name": "Bram", "level": 2, "tags": ["a"]}', 1400, "stop"),
        ]
    )
    s = settings()
    s.dm.context_length = 16384
    svc = LMStudioService(s)
    with budget(1000):
        await svc.generate_json("dm", Mini, [{"role": "user", "content": "go"}])
    await svc.aclose()
    sizes = [json.loads(c.request.content)["max_tokens"] for c in chat.calls]
    assert sizes[0] == 1000 and sizes[1] >= 1000 + 980
    # A later run remembers: its first try already has room for the thinking.
    svc2 = LMStudioService(s)
    with budget(1000):
        await svc2.generate_json("dm", Mini, [{"role": "user", "content": "go"}])
    await svc2.aclose()
    assert json.loads(chat.calls[2].request.content)["max_tokens"] >= 1000 + 1400
    assert loaded_dm.called
