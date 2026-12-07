"""The GPU gate: side by side on one model, first come first served."""

import asyncio

from app.llm.gate import GpuGate


def test_same_model_runs_side_by_side_other_model_waits_its_turn():
    async def main():
        gate = GpuGate(2)
        log: list[str] = []
        release = asyncio.Event()

        async def job(name: str, model: str):
            async with gate.use(model):
                log.append(f"{name} in")
                await release.wait()
                log.append(f"{name} out")

        tasks = [asyncio.create_task(job("a", "dm")), asyncio.create_task(job("b", "dm")),
                 asyncio.create_task(job("c", "worldgen")), asyncio.create_task(job("d", "dm"))]  # fmt: skip
        await asyncio.sleep(0.01)
        # a and b share the DM model; c needs the other model, and d queued behind c.
        assert log == ["a in", "b in"]
        release.set()
        await asyncio.gather(*tasks)
        assert log.index("c in") > log.index("b out")
        assert log.index("d in") > log.index("c in")
        assert gate.active == 0 and not gate.locked()

    asyncio.run(main())


def test_one_slot_is_one_at_a_time_and_a_cancelled_wait_frees_its_place():
    async def main():
        gate = GpuGate(1)
        hold = asyncio.Event()

        async def job():
            async with gate.use("dm"):
                await hold.wait()

        first = asyncio.create_task(job())
        second = asyncio.create_task(job())
        await asyncio.sleep(0.01)
        assert gate.active == 1 and gate.waiting() == 1
        second.cancel()
        await asyncio.sleep(0.01)
        hold.set()
        await first
        assert gate.active == 0 and not gate.locked()

    asyncio.run(main())
