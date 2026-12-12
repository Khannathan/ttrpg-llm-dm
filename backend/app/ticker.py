"""Runs every world's clock in the background while the server is up.

Every few seconds each world someone is in (a browser open on it, or a request in the
last two minutes) moves on by the real time that passed, capped so a PC waking from sleep
doesn't fast-forward the world. Each new game day runs the world's daily turn. A world in
the middle of a DM answer is left alone and catches up on the next tick.

A world nobody is in still gets its background work while the server is up (``background``):
skill training that carries on while its player is away, and parties left grinding (see
``app/play/away.py``). Its clock stays still.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import time
from typing import Any

from app.llm.activity import in_world
from app.play import clock

log = logging.getLogger(__name__)

TICK_S = float(os.environ.get("TTRPG_CLOCK_TICK", "5"))  # 0 turns the clock off (tests)
MAX_STEP_S = 30.0  # longest gap one tick will make up for
VISIT_WINDOW_S = 120.0
ANNOUNCE_EVERY_S = 30.0


class Ticker:
    def __init__(self, app_state: Any):
        self.app = app_state
        self.last: dict[str, float] = {}  # world -> when its clock last moved
        self.owed: dict[str, float] = {}  # real seconds a busy world still has to catch up
        self.announced: dict[str, float] = {}
        self._task: asyncio.Task | None = None
        self.rng = random.Random()  # the world's daily turns (tests seed it)
        self.started = time.time()  # the first backup of each world after a start is a daily one
        self.background: set[str] = set()  # worlds with work to do while nobody's in them

    def start(self) -> None:
        if TICK_S > 0 and self._task is None:
            self.find_background()
            self._task = asyncio.create_task(self._loop())

    def find_background(self) -> None:
        """At start-up: the worlds left with work for while their players are away."""
        for w in self.app.worlds.list():
            try:
                if self.has_background(self.app.worlds.open(w["id"])):
                    self.background.add(w["id"])
            except Exception:
                log.exception("Couldn't look at %s", w["id"])

    def has_background(self, store: Any) -> bool:
        from app.play import away
        from app.skills import training as trn

        if away.has_runs(store):
            return True
        return any(trn.away_on(h) for h in store.list_characters(owner="player"))

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            try:
                self.tick()
            except Exception:  # never let one bad world stop every clock
                log.exception("World clock tick failed")

    def awake(self, world_id: str, now: float) -> bool:
        if self.app.events.watching(world_id):
            return True
        return now - self.app.visits.get(world_id, 0.0) < VISIT_WINDOW_S

    def tick(self, now: float | None = None) -> None:
        from app.api.play import world_busy

        now = now or time.time()
        for world_id in list(self.background):
            if world_id in self.app.visits and self.awake(world_id, now):
                continue  # the full tick below does it
            if not self.app.worlds.exists(world_id) or world_busy(world_id):
                continue
            self.run_background(world_id, now)
        for world_id in list(self.app.visits):
            if not self.awake(world_id, now) or not self.app.worlds.exists(world_id):
                self.last.pop(world_id, None)  # asleep: the clock doesn't count this time
                continue
            step = min(MAX_STEP_S, now - self.last.get(world_id, now)) + self.owed.pop(world_id, 0.0)
            self.last[world_id] = now
            if world_busy(world_id):
                self.owed[world_id] = min(step, 10 * MAX_STEP_S)
                continue
            self.run(world_id, step, now)

    def run(self, world_id: str, real_seconds: float, now: float | None = None) -> int:
        with in_world(world_id):
            return self._run(world_id, real_seconds, now)

    def _run(self, world_id: str, real_seconds: float, now: float | None = None) -> int:
        now = now or time.time()
        store = self.app.worlds.open(world_id)
        if store.get_world_meta("status") != "ready":
            return 0
        days = clock.advance(store, real_seconds)
        if days:
            clock.new_days(store, days, self.rng)
        self.train(world_id, store, now)
        self.grind(world_id, store, now)
        self.back_up(world_id, store)
        if days or now - self.announced.get(world_id, 0.0) >= ANNOUNCE_EVERY_S:
            self.announced[world_id] = now
            self.app.events.publish(world_id, "clock", {"clock": clock.read(store), "new_day": bool(days)})
        return days

    def run_background(self, world_id: str, now: float | None = None) -> None:
        """A world nobody is in: only the work that goes on while players are away."""
        now = now or time.time()
        store = self.app.worlds.open(world_id)
        if store.get_world_meta("status") != "ready":
            return
        self.train(world_id, store, now)
        self.grind(world_id, store, now)

    def grind(self, world_id: str, store: Any, now: float) -> None:
        """Parties left grinding: play the fights due, or stop the run for a player who's back."""
        from app.play import adventures, away, parties

        accounts = self.app.accounts
        online = {a["id"] for a in accounts.online(self.app.events.connected())}
        host = accounts.host()["id"]
        for adventure in list(store.get_world_meta(away.RUNS) or []):
            present = False
            for hero_id in parties.players(store, adventure):
                hero = store.get_character(hero_id) or {}
                account = hero.get("account_id") or host
                if account in online and adventures.active_hero(store, account) == hero_id:
                    present = True
            try:
                with adventures.playing(adventure):
                    changed = away.tick(store, adventure, present, now, self.rng)
            except Exception:
                log.exception("Grinding in %s failed", world_id)
                continue
            if changed:
                self.app.events.publish(world_id, "changed", {"area": "play", "by": "", "who": "the game", "hero": adventure})
        if self.has_background(store):
            self.background.add(world_id)
        else:
            self.background.discard(world_id)

    def back_up(self, world_id: str, store: Any) -> None:
        from app.play import saves

        try:
            saves.backups(store, self.started)
        except Exception:  # a full disk shouldn't stop the clock
            log.exception("Backing up %s failed", world_id)

    def train(self, world_id: str, store: Any, now: float) -> None:
        """Settle skill training for heroes in this world, and tell their players."""
        from app.skills import service

        accounts = self.app.accounts
        online = {a["id"] for a in accounts.online(self.app.events.connected())}
        for hero_id, events in service.tick_world(store, online, accounts.host()["id"], now, self.rng).items():
            self.app.events.publish(world_id, "skills", {"hero": hero_id, "events": events})
