"""Ordered names asked again when a reply comes back short (2026-12-12: 9 of 20 bosses unnamed)."""

import asyncio

from app.storage.world_store import WorldStore
from app.worldgen import batches


def test_a_short_reply_is_followed_by_a_call_for_the_rest(tmp_path):
    store = WorldStore(tmp_path / "w.db")
    items = [{"id": i} for i in range(5)]
    replies = [
        {"bosses": [{"name": "A"}]},  # cut off after one
        {"bosses": [{"name": "B"}, {"name": "C"}, {"name": "D"}, {"name": "E"}]},
    ]
    asked = []

    async def ask(chunk):
        asked.append(len(chunk))
        return replies.pop(0)

    out = asyncio.run(batches.in_order(store, "bosses", "bosses", items, 5, ask))
    assert [b["name"] for b in out["bosses"]] == ["A", "B", "C", "D", "E"]
    assert asked == [5, 4]


def test_an_item_the_model_keeps_skipping_is_left_to_the_code(tmp_path):
    store = WorldStore(tmp_path / "w.db")
    replies = [{"bosses": [{"name": ""}]}, {"bosses": []}, {"bosses": [{"name": "B"}]}]

    async def ask(chunk):
        return replies.pop(0)

    out = asyncio.run(batches.in_order(store, "bosses", "bosses", [1, 2], 5, ask))
    assert out["bosses"] == [{}, {"name": "B"}]


def test_a_failed_batch_is_asked_again_before_the_list_goes_on_without(tmp_path):
    from app.llm.structured import StructuredOutputError

    store = WorldStore(tmp_path / "w.db")
    calls = []

    async def ask(task):
        calls.append(task)
        if len(calls) == 2:
            raise StructuredOutputError("cut off")
        return {"towns": [{"name": f"Town {len(calls)}-{i}"} for i in range(3)]}

    out = asyncio.run(batches.make_list(store, "towns", "towns", 6, lambda n, made: f"{n}", ask))
    assert len(out["towns"]) == 6 and len(calls) == 3
