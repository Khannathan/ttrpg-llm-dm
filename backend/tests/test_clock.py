"""The world's real-time clock and the background ticker."""

import asyncio
import time

from app.play import clock
from app.ticker import MAX_STEP_S, VISIT_WINDOW_S
from tests.test_play import game  # noqa: F401  (fixture)


def test_parts_of_the_day():
    assert clock.part_of_day(3 * 3600) == "night"
    assert clock.part_of_day(7 * 3600) == "dawn"
    assert clock.part_of_day(9 * 3600) == "morning"
    assert clock.part_of_day(13 * 3600) == "midday"
    assert clock.part_of_day(16 * 3600) == "afternoon"
    assert clock.part_of_day(19 * 3600) == "evening"
    assert clock.part_of_day(23 * 3600) == "night"


def test_an_hour_is_a_day(game):
    client, wid, pc, dm = game
    store = client.app.state.app.worlds.open(wid)
    store.set_world_meta("clock", {"day": 3})  # an older world: just a day number
    now = clock.read(store)
    assert now["day"] == 3 and now["time"] == "08:00" and now["part"] == "morning"
    assert clock.advance(store, 150) == 0  # 2.5 real minutes = one game hour
    assert clock.read(store)["time"] == "09:00"
    assert clock.advance(store, 3600) == 1
    assert clock.read(store)["day"] == 4 and clock.read(store)["time"] == "09:00"
    assert clock.advance(store, 2 * 3600) == 2
    assert clock.skip_days(store, 3) == 9 and clock.read(store)["time"] == "08:00"


def test_the_clock_runs_only_while_someone_is_there(game):
    client, wid, pc, dm = game
    app = client.app.state.app
    ticker = app.ticker
    store = app.worlds.open(wid)
    start = clock.read(store)["seconds"]
    t0 = time.time()
    app.visits[wid] = t0
    ticker.tick(now=t0)  # first sight: nothing to make up yet
    ticker.tick(now=t0 + 10)
    assert clock.read(store)["seconds"] == start + 10 * clock.SPEED

    # A PC waking from sleep doesn't fast-forward the world.
    app.visits[wid] = t0 + 10 + 3600
    ticker.tick(now=t0 + 10 + 3600)
    assert clock.read(store)["seconds"] == start + (10 + MAX_STEP_S) * clock.SPEED

    # Nobody's been here for a while: the world sleeps, and wakes without a jump.
    before = clock.read(store)["seconds"]
    later = t0 + VISIT_WINDOW_S + 10_000
    ticker.tick(now=later)
    assert clock.read(store)["seconds"] == before
    app.visits[wid] = later + 5
    ticker.tick(now=later + 5)
    ticker.tick(now=later + 6)
    assert clock.read(store)["seconds"] == before + 1 * clock.SPEED


def test_a_world_busy_with_the_dm_catches_up_later(game):
    from app.api.play import _locks

    client, wid, pc, dm = game
    app = client.app.state.app
    store = app.worlds.open(wid)
    start = clock.read(store)["seconds"]
    t0 = time.time()
    app.visits[wid] = t0
    app.ticker.tick(now=t0)
    lock = _locks.setdefault(f"{wid}:{pc}", asyncio.Lock())

    async def hold():
        await lock.acquire()

    asyncio.run(hold())
    try:
        app.ticker.tick(now=t0 + 5)
        assert clock.read(store)["seconds"] == start
    finally:
        lock.release()
    app.ticker.tick(now=t0 + 10)
    assert clock.read(store)["seconds"] == start + 10 * clock.SPEED


def test_the_time_is_announced(game):
    client, wid, pc, dm = game
    app = client.app.state.app
    sub = app.events.subscribe(wid, "someone")
    app.ticker.run(wid, 3600)
    event = sub.queue.get_nowait()
    assert event["kind"] == "clock" and event["new_day"] and event["clock"]["day"] == 2
    app.events.unsubscribe(wid, sub)
