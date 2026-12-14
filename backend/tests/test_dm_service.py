"""The DM service: live play first, short replies for short jobs, and the game's own text
when the model is crowded."""

import asyncio

import pytest

from app.config import LLMSettings
from app.llm.client import LLMBusy
from app.llm.gate import BACKGROUND, GpuGate, background, budget
from app.llm.structured import LMStudioService
from app.play import dm


def test_live_requests_go_before_background_ones():
    async def main():
        gate = GpuGate(1)
        log: list[str] = []
        hold = asyncio.Event()

        async def job(name: str, bg: bool = False):
            if bg:
                with background():
                    async with gate.use("dm"):
                        log.append(name)
                        await hold.wait()
            else:
                async with gate.use("dm"):
                    log.append(name)
                    await hold.wait()

        first = asyncio.create_task(job("first"))
        await asyncio.sleep(0.01)
        journal = asyncio.create_task(job("journal", bg=True))
        await asyncio.sleep(0.01)
        live = asyncio.create_task(job("live"))
        await asyncio.sleep(0.01)
        assert gate.waiting(BACKGROUND) == 1 and gate.waiting() == 2
        hold.set()
        await asyncio.gather(first, journal, live)
        assert log == ["first", "live", "journal"]

    asyncio.run(main())


def _service(**dm_kw):
    settings = LLMSettings()
    settings.dm = settings.dm.model_copy(update={"reasoning": "off", "max_tokens": 4096, **dm_kw})
    return LMStudioService(settings, client=object())


def test_a_budget_caps_reply_tokens_unless_the_model_thinks():
    svc = _service()
    prof = svc.profile("dm")
    assert svc._room("dm", prof) == 4096
    with budget(300):
        assert svc._room("dm", prof) == 300
    thinking = _service(reasoning="high")
    with budget(300):
        # Thinking gets 3 times the reply tokens, up to 3/4 of the 8,192 context.
        assert thinking._room("dm", thinking.profile("dm")) == 6144


def test_flavour_calls_step_aside_when_live_play_queues():
    class Crowded:
        def crowded(self, role):
            return True

        async def generate_json(self, *a, **k):  # pragma: no cover - never reached
            raise AssertionError("asked the model")

    with pytest.raises(LLMBusy):
        asyncio.run(dm.dm_round(Crowded(), None, {}, None, "sum up"))
    with pytest.raises(LLMBusy):
        asyncio.run(dm.dm_scene(Crowded(), None, {}, None, "describe"))
